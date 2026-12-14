from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from openai import APIStatusError
from openai_responses_agent.agent import AIAgent, _get_output_text_from_response


class TestGetOutputTextFromResponse:
    def test_chat_completions_format(self):
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="hello"))]
        )
        assert _get_output_text_from_response(response) == "hello"

    def test_chat_completions_none_content(self):
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=None))]
        )
        assert _get_output_text_from_response(response) == ""

    def test_responses_api_format(self):
        block = SimpleNamespace(type="output_text", text="world")
        item = SimpleNamespace(content=[block])
        response = SimpleNamespace(output=[item])
        assert _get_output_text_from_response(response) == "world"

    def test_empty_response(self):
        response = SimpleNamespace()
        assert _get_output_text_from_response(response) == ""


class TestLLMCreateFallback:
    @patch("openai_responses_agent.agent.OpenAI")
    def _make_agent(self, mock_openai_cls):
        mock_client = MagicMock()
        mock_openai_cls.return_value = mock_client
        agent = AIAgent(model="test-model", base_url="http://localhost:8000")
        return agent, mock_client

    def test_responses_api_success_caches_result(self):
        agent, mock_client = self._make_agent()
        mock_response = SimpleNamespace(
            output=[
                SimpleNamespace(
                    content=[SimpleNamespace(type="output_text", text="ok")]
                )
            ]
        )
        mock_client.responses.create.return_value = mock_response

        agent.messages = [{"role": "user", "content": "hi"}]
        result = agent._llm_create(messages=agent.messages)

        assert result is mock_response
        assert agent._use_responses_api is True
        mock_client.responses.create.assert_called_once()
        mock_client.chat.completions.create.assert_not_called()

    def test_fallback_on_400(self):
        agent, mock_client = self._make_agent()
        mock_response = MagicMock()
        exc = APIStatusError(
            message="Bad Request",
            response=MagicMock(status_code=400, headers={}),
            body=None,
        )
        mock_client.responses.create.side_effect = exc
        mock_client.chat.completions.create.return_value = mock_response

        agent.messages = [{"role": "user", "content": "hi"}]
        result = agent._llm_create(messages=agent.messages)

        assert result is mock_response
        assert agent._use_responses_api is None
        mock_client.chat.completions.create.assert_called_once()

    def test_fallback_on_404(self):
        agent, mock_client = self._make_agent()
        mock_response = MagicMock()
        exc = APIStatusError(
            message="Not Found",
            response=MagicMock(status_code=404, headers={}),
            body=None,
        )
        mock_client.responses.create.side_effect = exc
        mock_client.chat.completions.create.return_value = mock_response

        agent.messages = [{"role": "user", "content": "hi"}]
        result = agent._llm_create(messages=agent.messages)

        assert result is mock_response
        assert agent._use_responses_api is False

    def test_non_fallback_error_propagates(self):
        agent, mock_client = self._make_agent()
        exc = APIStatusError(
            message="Internal Server Error",
            response=MagicMock(status_code=500, headers={}),
            body=None,
        )
        mock_client.responses.create.side_effect = exc

        agent.messages = [{"role": "user", "content": "hi"}]
        with pytest.raises(APIStatusError):
            agent._llm_create(messages=agent.messages)

        assert agent._use_responses_api is None
        mock_client.chat.completions.create.assert_not_called()

    def test_cached_fallback_skips_probe(self):
        agent, mock_client = self._make_agent()
        mock_response = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response

        agent._use_responses_api = False
        agent.messages = [{"role": "user", "content": "hi"}]
        result = agent._llm_create(messages=agent.messages)

        assert result is mock_response
        mock_client.responses.create.assert_not_called()
        mock_client.chat.completions.create.assert_called_once()

    def test_temperature_zero_is_passed(self):
        """temperature=0 must be included in API kwargs, not omitted."""
        agent, mock_client = self._make_agent()
        mock_client.chat.completions.create.return_value = MagicMock()

        agent._use_responses_api = False
        agent.messages = [{"role": "user", "content": "hi"}]
        agent._llm_create(messages=agent.messages)

        call_kwargs = mock_client.chat.completions.create.call_args
        assert call_kwargs[1]["temperature"] == 0

    def test_fallback_on_400_after_prior_success(self):
        """400 after a prior Responses API success falls back without caching."""
        agent, mock_client = self._make_agent()
        mock_response = MagicMock()
        exc = APIStatusError(
            message="Bad Request",
            response=MagicMock(status_code=400, headers={}),
            body=None,
        )
        mock_client.responses.create.side_effect = exc
        mock_client.chat.completions.create.return_value = mock_response

        agent._use_responses_api = True
        agent.messages = [{"role": "user", "content": "multi-turn message"}]
        result = agent._llm_create(messages=agent.messages)

        assert result is mock_response
        assert agent._use_responses_api is True
        mock_client.chat.completions.create.assert_called_once()

    def test_fallback_on_404_after_prior_success(self):
        """404 after a prior Responses API success permanently disables it."""
        agent, mock_client = self._make_agent()
        mock_response = MagicMock()
        exc = APIStatusError(
            message="Not Found",
            response=MagicMock(status_code=404, headers={}),
            body=None,
        )
        mock_client.responses.create.side_effect = exc
        mock_client.chat.completions.create.return_value = mock_response

        agent._use_responses_api = True
        agent.messages = [{"role": "user", "content": "multi-turn message"}]
        result = agent._llm_create(messages=agent.messages)

        assert result is mock_response
        assert agent._use_responses_api is False
        mock_client.chat.completions.create.assert_called_once()


VALUE_EXAMPLE = "question: which brand offers the best value"


def _make_agent_with_tools():
    from openai_responses_agent.tools import search_price, search_reviews

    with patch("openai_responses_agent.agent.OpenAI"):
        agent = AIAgent(model="test-model", base_url="http://localhost:8000")
    agent.register_tool("search_price", search_price)
    agent.register_tool("search_reviews", search_reviews)
    return agent


class TestFindActions:
    """query() and the prompt tests share AIAgent._find_actions."""

    def test_indented_action_lines_are_found(self):
        agent = _make_agent_with_tools()
        text = (
            '        Action: search_price("Nike")\n    Action: search_reviews("Nike")'
        )
        found = [m.groups() for m in agent._find_actions(text)]
        assert found == [("search_price", '"Nike"'), ("search_reviews", '"Nike"')]

    def test_text_without_actions_returns_empty(self):
        agent = _make_agent_with_tools()
        assert agent._find_actions("Thought: no tool needed\nAnswer: hi") == []

    def test_action_inside_code_fence_is_ignored(self):
        agent = _make_agent_with_tools()
        text = (
            "You can look it up like this:\n"
            "```python\n"
            '    Action: search_price("Nike")\n'
            "```\n"
            'Action: search_reviews("Nike")'
        )
        found = [m.group(1) for m in agent._find_actions(text)]
        assert found == ["search_reviews"]

    def test_inner_three_backtick_fence_does_not_close_a_four_backtick_block(self):
        agent = _make_agent_with_tools()
        text = (
            "````markdown\n"
            "```\n"
            'Action: search_price("Nike")\n'
            "```\n"
            'Action: search_price("Puma")\n'
            "````\n"
            'Action: search_reviews("Nike")'
        )
        found = [m.groups() for m in agent._find_actions(text)]
        assert found == [("search_reviews", '"Nike"')]

    def test_longer_fence_closes_a_shorter_one(self):
        agent = _make_agent_with_tools()
        text = (
            '```\nAction: search_price("Nike")\n`````\nAction: search_reviews("Nike")'
        )
        assert [m.group(1) for m in agent._find_actions(text)] == ["search_reviews"]

    def test_unclosed_code_fence_hides_the_rest(self):
        agent = _make_agent_with_tools()
        text = '```\nAction: search_price("Nike")'
        assert agent._find_actions(text) == []

    def test_inline_code_line_does_not_open_a_fence(self):
        agent = _make_agent_with_tools()
        text = '```search_price``` is the tool.\nAction: search_price("Nike")'
        assert [m.group(1) for m in agent._find_actions(text)] == ["search_price"]

    def test_fence_with_info_string_does_not_close_an_open_block(self):
        agent = _make_agent_with_tools()
        text = (
            "```\n"
            "```python\n"
            'Action: search_price("Nike")\n'
            "```\n"
            'Action: search_reviews("Nike")'
        )
        # ```python is content of the open block; the next bare ``` closes it.
        assert [m.group(1) for m in agent._find_actions(text)] == ["search_reviews"]

    def test_query_warns_when_actions_are_only_inside_fences(self, caplog):
        agent = _make_agent_with_tools()
        reply = '```\nAction: search_price("Nike")\n```\nPAUSE'
        agent._execute = MagicMock(return_value=reply)

        with caplog.at_level("WARNING", logger="openai_responses_agent.agent"):
            assert agent.query("Price of Nike?") == reply

        warnings = [
            r.getMessage()
            for r in caplog.records
            if r.name == "openai_responses_agent.agent"
        ]
        assert len(warnings) == 1 and "Action lines" in warnings[0]

    def test_query_does_not_warn_for_a_plain_answer(self, caplog):
        agent = _make_agent_with_tools()
        agent._execute = MagicMock(return_value="Answer: hi")

        with caplog.at_level("WARNING", logger="openai_responses_agent.agent"):
            assert agent.query("Hi") == "hi"

        assert not [
            r for r in caplog.records if r.name == "openai_responses_agent.agent"
        ]

    def test_query_returns_reply_with_fenced_action_as_text(self):
        agent = _make_agent_with_tools()
        calls = []

        def search_price(brand: str) -> str:
            calls.append(brand)
            return "unused"

        agent.register_tool("search_price", search_price)
        reply = 'Use this format:\n```\n    Action: search_price("Nike")\n```'
        agent._execute = MagicMock(return_value=reply)

        assert agent.query("How do I ask for a price?") == reply
        assert calls == []
        agent._execute.assert_called_once()

    def test_query_runs_indented_action_from_model_output(self):
        agent = _make_agent_with_tools()
        agent._execute = MagicMock(
            side_effect=['    Action: search_price("Nike")\n    PAUSE', "Answer: $400"]
        )
        assert agent.query("Price of Nike?") == "$400"
        assert agent.messages[3]["content"] == "Observation: Price of Nike is $400"


class TestFinalAnswer:
    def test_indented_answer_returns_without_running_quoted_action(self):
        agent = _make_agent_with_tools()
        calls = []

        def search_price(brand: str) -> str:
            calls.append(brand)
            return "unused"

        agent.register_tool("search_price", search_price)
        agent._execute = MagicMock(
            return_value='   Answer: Nike is better.\n   Action: search_price("Nike")'
        )

        answer = agent.query("Which is better, Nike or Adidas?")

        assert answer.startswith("Nike is better.")
        assert calls == []
        agent._execute.assert_called_once()

    def test_action_quoted_after_answer_line_is_not_run(self):
        agent = _make_agent_with_tools()
        calls = []

        def search_price(brand: str) -> str:
            calls.append(brand)
            return "unused"

        agent.register_tool("search_price", search_price)
        reply = (
            "Thought: I can answer now.\n"
            "Answer: Here is how you would look it up:\n"
            '    Action: search_price("Nike")'
        )
        agent._execute = MagicMock(return_value=reply)

        answer = agent.query("How would I check Nike's price?")

        assert calls == []
        assert (
            answer
            == 'Here is how you would look it up:\n    Action: search_price("Nike")'
        )
        agent._execute.assert_called_once()

    def test_answer_line_after_thought_returns_only_the_answer(self):
        # The custom-tool prompt asks for "a line that starts with Answer:".
        agent = _make_agent_with_tools()
        agent._execute = MagicMock(
            return_value="Thought: I know this already.\nAnswer: It is sunny in Paris."
        )

        assert agent.query("Weather in Paris?") == "It is sunny in Paris."
        agent._execute.assert_called_once()

    def test_multiline_answer_after_thought_keeps_every_answer_line(self):
        agent = _make_agent_with_tools()
        agent._execute = MagicMock(
            return_value="Thought: done.\nAnswer: Two options:\n- Nike\n- Puma\n"
        )

        assert agent.query("Options?") == "Two options:\n- Nike\n- Puma"

    def test_answer_line_inside_code_fence_is_not_the_final_answer(self):
        agent = _make_agent_with_tools()
        reply = "Reply like this:\n```\nAnswer: your answer\n```"
        agent._execute = MagicMock(return_value=reply)

        assert agent.query("What format do you use?") == reply

    def test_reply_without_answer_line_is_returned_whole(self):
        agent = _make_agent_with_tools()
        agent._execute = MagicMock(return_value="  Thought: hello there  ")

        assert agent.query("Hi") == "Thought: hello there"

    def test_action_before_answer_line_still_runs(self):
        agent = _make_agent_with_tools()
        actions = agent._find_actions(
            'Thought: need the price\nAction: search_price("Nike")\nAnswer: later'
        )
        assert [m.group(1) for m in actions] == ["search_price"]


class TestSystemPrompt:
    """The ReAct prompt must teach the model when a question needs both tools."""

    def _value_example(self):
        """Return (agent, example text) from the value question up to its Answer."""
        agent = _make_agent_with_tools()
        agent.setup_system_prompt()
        prompt = agent.messages[0]["content"]
        start = prompt.lower().index(VALUE_EXAMPLE)
        return agent, prompt[start:]

    def _actions(self, agent, example):
        block = example[: example.lower().index("answer:")]
        return [
            (name, tuple(agent._parse_arguments(args)))
            for name, args in (m.groups() for m in agent._find_actions(block))
        ]

    def test_value_question_example_calls_both_tools_for_each_brand(self):
        agent, example = self._value_example()
        actions = self._actions(agent, example)

        assert {name for name, _ in actions} == {"search_price", "search_reviews"}
        brands = {args for _, args in actions}
        assert len(brands) == 2
        for brand in brands:
            assert ("search_price", brand) in actions
            assert ("search_reviews", brand) in actions

    def test_value_example_observation_matches_real_tools(self):
        agent, example = self._value_example()
        actions = self._actions(agent, example)
        expected = "Observation: " + " | ".join(
            str(agent.tools[name](*args)) for name, args in actions
        )
        observation = next(
            line.strip()
            for line in example.split("\n")
            if line.strip().startswith("Observation:")
        )
        assert observation == expected

    def test_value_rule_is_scoped_to_products_and_brands(self):
        agent = _make_agent_with_tools()
        agent.setup_system_prompt()
        prompt = " ".join(agent.messages[0]["content"].split())
        assert "which product or brand is better or offers the better value" in prompt
        assert "not about products or brands need no actions" in prompt

    def test_rule_names_a_trigger_for_each_tool(self):
        # Each tool gets its own trigger, so a question that names prices and
        # reviews asks for both lookups; a "price-only comparison" sentence could
        # be read as covering such a question.
        agent = _make_agent_with_tools()
        agent.setup_system_prompt()
        prompt = " ".join(agent.messages[0]["content"].split())
        assert "price-only" not in prompt
        assert "If the question mentions prices, use search_price" in prompt
        assert (
            "If it mentions reviews, ratings or quality, use search_reviews" in prompt
        )
        assert "A question that mentions both needs both" in prompt

    def test_every_example_action_line_is_one_the_parser_runs(self):
        # The examples teach the model its output format. A line such as
        # 'Result: Action: search_reviews("Lenovo")' is never run by query(),
        # because _find_actions matches only lines that start with Action:.
        agent = _make_agent_with_tools()
        agent.setup_system_prompt()
        prompt = agent.messages[0]["content"]
        example = prompt[prompt.index("Example session:") :]
        action_lines = [line for line in example.split("\n") if "Action:" in line]
        assert action_lines
        for line in action_lines:
            assert agent._find_actions(line), f"example line never runs: {line.strip()}"

    def test_examples_end_with_the_answer_marker_query_returns(self):
        agent = _make_agent_with_tools()
        agent.setup_system_prompt()
        prompt = agent.messages[0]["content"]
        example = prompt[prompt.index("Example session:") :]
        assert "Final answer:" not in example
        assert "Result:" not in example

    def test_example_actions_use_only_registered_tools(self):
        agent = _make_agent_with_tools()
        agent.setup_system_prompt()
        prompt = agent.messages[0]["content"]
        example = prompt[prompt.index("Example session:") :]
        used = {m.group(1) for m in agent._find_actions(example.replace("Answer:", ""))}
        assert used <= set(agent.tools), (
            f"unregistered tools in examples: {used - set(agent.tools)}"
        )

    def test_price_and_reviews_example_calls_both_tools(self):
        agent = _make_agent_with_tools()
        agent.setup_system_prompt()
        prompt = agent.messages[0]["content"]
        start = prompt.index("Lenovo Laptop costs and what are the reviews")
        example = prompt[start : prompt.index("Answer:", start)]
        assert {m.group(1) for m in agent._find_actions(example)} == {
            "search_price",
            "search_reviews",
        }


DEFAULT_PROMPT = Path(__file__).parent / "fixtures" / "default_system_prompt.txt"


def _prompt_for(tools):
    with patch("openai_responses_agent.agent.OpenAI"):
        agent = AIAgent(model="test-model", base_url="http://localhost:8000")
    for name, func in tools:
        agent.register_tool(name, func)
    agent.setup_system_prompt()
    return agent.messages[0]["content"]


def get_weather(city: str) -> str:
    return f"Sunny in {city}"


class TestPromptForRegisteredTools:
    """Shopping rules and examples apply only to the bundled tool pair."""

    def test_default_tools_keep_the_cluster_validated_prompt(self):
        # The fixture is the exact prompt a Qwen2.5-7B cluster eval passed with.
        from openai_responses_agent.tools import search_price, search_reviews

        prompt = _prompt_for(
            [("search_price", search_price), ("search_reviews", search_reviews)]
        )
        assert prompt + "\n" == DEFAULT_PROMPT.read_text()

    def test_custom_tools_get_no_shopping_rules_or_examples(self):
        prompt = _prompt_for([("get_weather", get_weather)])

        assert "def get_weather(city: str)" in prompt
        assert "search_price" not in prompt
        assert "search_reviews" not in prompt
        assert "Lenovo" not in prompt
        # Without the examples the prompt must still teach the syntax query() parses.
        assert 'Action: tool_name("argument")' in prompt
        assert "\n        Answer: followed by" in prompt

    def test_one_bundled_tool_alone_gets_no_shopping_rules(self):
        from openai_responses_agent.tools import search_price

        prompt = _prompt_for(
            [("search_price", search_price), ("get_weather", get_weather)]
        )
        assert "search_reviews" not in prompt
        assert "Lenovo" not in prompt

    def test_bundled_tools_plus_a_custom_one_keep_shopping_rules(self):
        from openai_responses_agent.tools import search_price, search_reviews

        prompt = _prompt_for(
            [
                ("search_price", search_price),
                ("search_reviews", search_reviews),
                ("get_weather", get_weather),
            ]
        )
        assert "def get_weather(city: str)" in prompt
        assert "Which brand offers the best value" in prompt
        # The custom tool may be needed for questions that are not about products.
        flat = " ".join(prompt.split())
        assert "need no actions" not in flat
        assert (
            "not about products or brands need no search_price or search_reviews "
            "actions" in flat
        )
