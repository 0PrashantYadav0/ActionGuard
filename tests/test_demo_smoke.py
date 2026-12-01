"""The optional Claude demo builds its tools without credentials or network calls."""
import importlib.util
import unittest

from actionguard import Guard


@unittest.skipUnless(importlib.util.find_spec("anthropic"), "optional demo dependency not installed")
class ClaudeDemoSmokeTest(unittest.TestCase):
    def test_tools_construct(self):
        import demo.claude_agent as agent
        from demo.mock_tools import build_tools

        tools = [agent.traced(t) for t in build_tools(Guard("claude-agent", token="unused"))]
        names = {t.to_dict()["name"] for t in tools}
        self.assertEqual(names, {"read_file", "run_shell", "http_request", "send_email", "db_query", "transfer_funds"})
        schema = next(t for t in tools if t.name == "transfer_funds").to_dict()["input_schema"]
        self.assertEqual(set(schema["required"]), {"amount", "to_account"})


if __name__ == "__main__":
    unittest.main()
