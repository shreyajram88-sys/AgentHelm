"""Shared LangChain adapter logic for OpenAI-compatible chat endpoints."""

import logging
import math
import random
import re
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, TypeVar

from pydantic import BaseModel

from llm.base import LLMExecutionMetadata, LLMResult
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.pacing import ASSUMED_REPLY_TOKENS, TokenBudget
from llm.run_control import active_control

SchemaT = TypeVar("SchemaT", bound=BaseModel)
CHARS_PER_TOKEN = 4  # Rough estimate; avoids downloading a model-specific tokenizer.
# The model ran out of room or broke the reply format; the same request may well work if shorter.
UNUSABLE_REPLY_CODES = {"json_validate_failed", "finish_length"}
# The model probably did the work, so its unreported tokens are estimated.
PAID_FAILURES = {LLMErrorCategory.MALFORMED_RESPONSE, LLMErrorCategory.TIMEOUT}
SHORTER_REPLY_NOTE = (
    "Your previous reply was cut off or did not match the required format. Reply again, much "
    "shorter: at most 400 words in total, keeping only the most important points."
)
PLAIN_REPLY_NOTE = (
    "Reply again as plain text, not JSON, giving only the content itself in at most 600 words."
)
logger = logging.getLogger(__name__)


def _sleep(seconds: float) -> None:
    control = active_control.get()
    if control:
        control.wait(seconds)
    else:
        time.sleep(seconds)


def _estimated_tokens(messages: Sequence[Any]) -> float:
    return sum(len(text) for _, text in messages) / CHARS_PER_TOKEN


def classify_provider_error(error: Exception) -> tuple[LLMErrorCategory, bool]:
    """Classify SDK errors by safe type/status without retaining provider text."""
    name = type(error).__name__.lower()
    status = getattr(error, "status_code", None)
    code = str(getattr(error, "code", "") or "").lower()
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        error_body = body.get("error")
        if isinstance(error_body, dict):
            code = str(error_body.get("code") or code).lower()
    if code in {"context_length_exceeded", "token_limit_exceeded", "max_tokens_exceeded"}:
        return LLMErrorCategory.TOKEN_LIMIT, False
    if code == "json_validate_failed":
        return LLMErrorCategory.MALFORMED_RESPONSE, False
    if "authentication" in name or status in {401, 403}:
        return LLMErrorCategory.AUTHENTICATION, False
    if "notfound" in name or status == 404 or code in {"model_not_found", "model_decommissioned"}:
        return LLMErrorCategory.INVALID_MODEL, False
    if "ratelimit" in name or status == 429:
        return LLMErrorCategory.RATE_LIMIT, True
    if "timeout" in name or status == 408:
        return LLMErrorCategory.TIMEOUT, True
    if "connection" in name:
        return LLMErrorCategory.CONNECTION, True
    if isinstance(status, int) and status >= 500:
        return LLMErrorCategory.PROVIDER, True
    if "lengthfinishreason" in name:
        return LLMErrorCategory.MALFORMED_RESPONSE, False
    if "outputparser" in name or isinstance(error, (ValueError, TypeError, AttributeError)):
        return LLMErrorCategory.MALFORMED_RESPONSE, False
    if status == 422:
        return LLMErrorCategory.MALFORMED_RESPONSE, False
    return LLMErrorCategory.PROVIDER, False


def safe_error_details(error: Exception) -> dict[str, Any]:
    """Extract only fields that cannot carry prompts, keys, or provider prose."""
    status = getattr(error, "status_code", None)
    code = getattr(error, "provider_code", None) or getattr(error, "code", None)
    body = getattr(error, "body", None)
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        code = body["error"].get("code") or code
    if "lengthfinishreason" in type(error).__name__.lower():
        code = "finish_length"
    is_identifier = isinstance(code, str) and re.fullmatch(r"[a-z_]{1,64}", code)
    return {
        "provider_status": status if isinstance(status, int) else None,
        "provider_code": code if is_identifier else None,
        "error_type": type(error).__name__,
    }


def requested_wait_seconds(error: Exception) -> float | None:
    """Return the provider's ``retry-after`` delay, or None if absent or unusable."""
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        seconds = float(headers.get("retry-after"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return max(seconds, 1.0)  # A zero delay must still count towards the cap.


class LangChainCompatibleProvider:
    """Adds schema parsing, bounded transient retries, usage extraction, and safe logs."""

    def __init__(
        self,
        *,
        provider_name: str,
        model_name: str,
        client: Any,
        structured_output_method: str,
        max_retries: int,
        retry_base_seconds: float,
        retry_max_seconds: float,
        max_prompt_tokens: int | None = None,
        rate_limit_max_wait_seconds: float = 0,
        tokens_per_minute: int = 0,
        max_reply_tokens: int = 0,
    ) -> None:
        self.provider_name = provider_name
        self.model_name = model_name
        self.client = client
        self.structured_output_method = structured_output_method
        self.max_retries = max_retries
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds
        self.max_prompt_tokens = max_prompt_tokens
        self.rate_limit_max_wait_seconds = rate_limit_max_wait_seconds
        self.max_reply_tokens = max_reply_tokens
        self.budget = TokenBudget(tokens_per_minute) if tokens_per_minute else None

    def generate(
        self,
        messages: Sequence[Any],
        *,
        agent_name: str,
        response_schema: type[SchemaT] | None = None,
        mock_response: Any = None,
    ) -> LLMResult:
        del mock_response
        started_at = datetime.now(UTC)
        started = perf_counter()
        retries = 0
        rate_limit_waits = 0
        waited = 0.0
        shorter_retries = 0
        attempt_messages = messages
        # Replies that define a plain-text form can be retried without the format that failed.
        from_plain_text = getattr(response_schema, "from_plain_text", None)
        attempt_schema = response_schema
        control = active_control.get()
        while True:
            requested_wait = None
            try:
                self._check_prompt_size(messages)
                prompt_tokens = _estimated_tokens(attempt_messages)
                # Set aside the longest possible reply, so no reply can pass the run's limit.
                reserved = prompt_tokens + self.max_reply_tokens
                if control:
                    control.check(upcoming_tokens=reserved)
                waited += self._pace(prompt_tokens, agent_name, waited)
                if control:
                    control.begin_request(reserved)
                content, raw = self._invoke(attempt_messages, attempt_schema)
                if attempt_schema is not response_schema:
                    content = from_plain_text(content)
                metadata = self._metadata(
                    raw,
                    agent_name,
                    started_at,
                    perf_counter() - started,
                    retries + rate_limit_waits + shorter_retries,
                    "success",
                    None,
                )
                metadata.rate_limit_wait_seconds = waited
                if control and metadata.total_tokens is None:
                    control.tokens += prompt_tokens + ASSUMED_REPLY_TOKENS
                if self.budget:
                    self.budget.spend(metadata.total_tokens or prompt_tokens + ASSUMED_REPLY_TOKENS)
                logger.info(
                    "LLM request completed",
                    extra=self._log_fields(metadata),
                )
                return LLMResult(content=content, metadata=metadata)
            except LLMExecutionError as exc:
                category, retryable = exc.category, exc.retryable
                details = safe_error_details(exc)
            except Exception as exc:
                category, retryable = classify_provider_error(exc)
                details = safe_error_details(exc)
                if category == LLMErrorCategory.RATE_LIMIT:
                    requested_wait = requested_wait_seconds(exc)

            if control and details["provider_code"] == "finish_length":
                control.tokens += prompt_tokens + (self.max_reply_tokens or ASSUMED_REPLY_TOKENS)
            elif control and category in PAID_FAILURES:
                control.tokens += prompt_tokens + ASSUMED_REPLY_TOKENS

            if self.budget and requested_wait is not None:
                self.budget.refused(prompt_tokens, requested_wait)
            elif self.budget and details["provider_code"] in UNUSABLE_REPLY_CODES:
                self.budget.spend(prompt_tokens + ASSUMED_REPLY_TOKENS)

            if requested_wait is not None and self.rate_limit_max_wait_seconds > 0:
                # The provider named a delay, so guessing a shorter one would only fail again.
                retryable = False
                within_cap = waited + requested_wait <= self.rate_limit_max_wait_seconds
                if self.max_retries > 0 and within_cap:
                    logger.warning(
                        "LLM rate limit reached; waiting as requested",
                        extra={
                            "provider": self.provider_name,
                            "model": self.model_name,
                            "agent_name": agent_name,
                            "wait_seconds": requested_wait,
                            "error_category": category.value,
                            **details,
                        },
                    )
                    rate_limit_waits += 1
                    waited += requested_wait
                    _sleep(requested_wait)
                    continue

            if (
                details["provider_code"] in UNUSABLE_REPLY_CODES
                and not shorter_retries
                and self.max_retries > 0
            ):
                logger.warning(
                    "LLM reply was unusable; asking once more",
                    extra={
                        "provider": self.provider_name,
                        "model": self.model_name,
                        "agent_name": agent_name,
                        "error_category": category.value,
                        **details,
                    },
                )
                shorter_retries = 1
                note = SHORTER_REPLY_NOTE
                if from_plain_text and details["provider_code"] == "json_validate_failed":
                    attempt_schema = None
                    note = "Your previous reply did not match the required JSON format. " + getattr(
                        response_schema, "plain_text_note", PLAIN_REPLY_NOTE
                    )
                attempt_messages = [*messages, ("system", note)]
                continue

            if retryable and retries < self.max_retries:
                delay_ceiling = min(
                    self.retry_max_seconds,
                    self.retry_base_seconds * (2**retries),
                )
                delay = random.uniform(0, delay_ceiling)
                logger.warning(
                    "Transient LLM request failure; retrying",
                    extra={
                        "provider": self.provider_name,
                        "model": self.model_name,
                        "agent_name": agent_name,
                        "retry_count": retries + 1,
                        "error_category": category.value,
                        **details,
                    },
                )
                retries += 1
                _sleep(delay)
                continue

            metadata = LLMExecutionMetadata(
                provider=self.provider_name,
                model=self.model_name,
                agent_name=agent_name,
                started_at=started_at,
                duration_seconds=perf_counter() - started,
                retry_count=retries + rate_limit_waits + shorter_retries,
                rate_limit_wait_seconds=waited,
                status="error",
                error_category=category.value,
                **details,
            )
            logger.error("LLM request failed", extra=self._log_fields(metadata))
            raise LLMExecutionError(category, retryable=retryable, metadata=metadata) from None

    def _pace(self, prompt_tokens: float, agent_name: str, waited: float) -> float:
        """Hold back a request that would be refused; refusals may count towards daily limits."""
        wait = self.budget.wait_for(prompt_tokens) if self.budget else 0.0
        # Beyond the cap, let the provider decide: the local figure is only an estimate.
        if wait < 0.05 or waited + wait > self.rate_limit_max_wait_seconds:
            return 0.0
        logger.info(
            "Waiting for the per-minute token limit before sending",
            extra={
                "provider": self.provider_name,
                "model": self.model_name,
                "agent_name": agent_name,
                "wait_seconds": round(wait, 1),
            },
        )
        _sleep(wait)
        return wait

    def _check_prompt_size(self, messages: Sequence[Any]) -> None:
        if self.max_prompt_tokens is None:
            return
        if _estimated_tokens(messages) > self.max_prompt_tokens:
            raise LLMExecutionError(
                LLMErrorCategory.TOKEN_LIMIT, provider_code="local_prompt_limit"
            )

    def _invoke(
        self, messages: Sequence[Any], response_schema: type[SchemaT] | None
    ) -> tuple[Any, Any]:
        if response_schema is None:
            raw = self.client.invoke(messages)
            content = getattr(raw, "content", raw)
            reason = (getattr(raw, "response_metadata", None) or {}).get("finish_reason")
            if reason == "length" or (isinstance(content, str) and not content.strip()):
                raise LLMExecutionError(
                    LLMErrorCategory.MALFORMED_RESPONSE,
                    provider_code=f"finish_{reason}" if reason else None,
                )
            return content, raw

        runnable = self.client.with_structured_output(
            response_schema,
            method=self.structured_output_method,
            include_raw=True,
            # Constrained decoding; replies can still fail, for example when cut off.
            strict=True if self.structured_output_method == "json_schema" else None,
        )
        response = runnable.invoke(messages)
        if not isinstance(response, dict) or response.get("parsed") is None:
            raw = response.get("raw") if isinstance(response, dict) else None
            reason = (getattr(raw, "response_metadata", None) or {}).get("finish_reason")
            raise LLMExecutionError(
                LLMErrorCategory.MALFORMED_RESPONSE,
                provider_code=f"finish_{reason}" if reason else None,
            )
        return response["parsed"], response.get("raw")

    def _metadata(
        self,
        raw: Any,
        agent_name: str,
        started_at: datetime,
        duration_seconds: float,
        retry_count: int,
        status: str,
        error_category: str | None,
    ) -> LLMExecutionMetadata:
        response_metadata = getattr(raw, "response_metadata", {}) or {}
        usage = getattr(raw, "usage_metadata", None) or response_metadata.get("token_usage") or {}
        return LLMExecutionMetadata(
            provider=self.provider_name,
            model=self.model_name,
            agent_name=agent_name,
            request_id=(
                response_metadata.get("request_id")
                or response_metadata.get("id")
                or getattr(raw, "id", None)
            ),
            started_at=started_at,
            duration_seconds=duration_seconds,
            input_tokens=usage.get("input_tokens", usage.get("prompt_tokens")),
            output_tokens=usage.get("output_tokens", usage.get("completion_tokens")),
            total_tokens=usage.get("total_tokens"),
            retry_count=retry_count,
            status=status,
            error_category=error_category,
        )

    @staticmethod
    def _log_fields(metadata: LLMExecutionMetadata) -> dict[str, Any]:
        return {
            "provider": metadata.provider,
            "model": metadata.model,
            "agent_name": metadata.agent_name,
            "request_id": metadata.request_id,
            "duration_seconds": metadata.duration_seconds,
            "input_tokens": metadata.input_tokens,
            "output_tokens": metadata.output_tokens,
            "total_tokens": metadata.total_tokens,
            "retry_count": metadata.retry_count,
            "rate_limit_wait_seconds": metadata.rate_limit_wait_seconds,
            "status": metadata.status,
            "error_category": metadata.error_category,
            "provider_status": metadata.provider_status,
            "provider_code": metadata.provider_code,
            "error_type": metadata.error_type,
        }
