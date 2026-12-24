from tests.stubs import ScriptedLLM, StubResearch, planned


class RecordingResearch(StubResearch):
    def __init__(self):
        super().__init__()
        self.queries = []

    def search(self, query, *, limit=5):
        self.queries.append(query)
        return super().search(query, limit=limit)


def queries_for(run_live, **task_fields):
    research = RecordingResearch()
    run_live(ScriptedLLM([planned("r1", "research", **task_fields)]), research=research)
    return research.queries


def test_research_searches_with_the_planned_query(run_live):
    queries = queries_for(run_live, search_query=" language model reliability evaluation ")
    assert queries == ["language model reliability evaluation"]


def test_research_without_a_query_searches_the_description_not_an_input_label(run_live):
    assert queries_for(run_live, search_query=" ", required_inputs=["T1"]) == ["r1"]


def test_planner_is_asked_for_a_search_query(run_live):
    llm = ScriptedLLM([planned("w1", "writing")])
    run_live(llm)
    assert "set search_query to 3 to 8 keywords" in llm.messages[0][0][1]
