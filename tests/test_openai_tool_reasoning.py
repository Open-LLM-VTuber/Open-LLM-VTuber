import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock

import httpx
from openai import AsyncOpenAI

from src.open_llm_vtuber.agent.agents.basic_memory_agent import BasicMemoryAgent
from src.open_llm_vtuber.agent.stateless_llm.openai_compatible_llm import AsyncLLM


class ToolReasoningTests(IsolatedAsyncioTestCase):
    async def run_turn(self, reasoning):
        requests = []
        tool_call = {
            "index": 0,
            "id": "call_1",
            "type": "function",
            "function": {"name": "lookup", "arguments": "{}"},
        }

        def respond(request):
            requests.append(json.loads(request.content))
            if len(requests) == 1:
                deltas = [{"reasoning_content": part} for part in reasoning]
                deltas.extend([{"tool_calls": [tool_call]}, {}])
            else:
                deltas = [{"content": "done"}]
            frames = [
                "data: "
                + json.dumps(
                    {
                        "id": "completion",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": "MiniMax-M4",
                        "choices": [{"index": 0, "delta": delta}],
                    }
                )
                for delta in deltas
            ]
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text="\n\n".join(frames + ["data: [DONE]", ""]),
            )

        async def execute_tools(**kwargs):
            yield {
                "type": "final_tool_results",
                "results": [
                    {"role": "tool", "tool_call_id": "call_1", "content": "result"}
                ],
            }

        llm = AsyncLLM(model="MiniMax-M4", base_url="https://example.test/v1")
        await llm.client.close()
        async with AsyncOpenAI(
            base_url=llm.base_url,
            api_key="test",
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
        ) as llm.client:
            agent = BasicMemoryAgent(
                llm, "system", None, tool_executor=Mock(execute_tools=execute_tools)
            )
            output = [
                event
                async for event in agent._openai_tool_interaction_loop(
                    [{"role": "user", "content": "lookup"}],
                    [{"type": "function", "function": {"name": "lookup"}}],
                )
            ]
        self.assertEqual("".join(output), "done")
        assistant = requests[1]["messages"][-2]
        self.assertEqual(assistant["tool_calls"][0]["id"], "call_1")
        return assistant

    async def test_tool_follow_up_preserves_streamed_reasoning(self):
        assistant = await self.run_turn(["first ", "second"])
        self.assertEqual(assistant["reasoning_content"], "first second")

    async def test_tool_follow_up_without_reasoning(self):
        assistant = await self.run_turn([])
        self.assertNotIn("reasoning_content", assistant)
