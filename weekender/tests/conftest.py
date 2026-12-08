"""Test setup: run with no API keys and no network, before any app module is imported."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # weekender/

for key in (
    "TICKETMASTER_API_KEY", "GOOGLE_PLACES_KEY", "PARALLEL_API_KEY", "ANTHROPIC_API_KEY",
    "LANGSMITH_API_KEY", "REDIS_URL", "UPSTASH_REDIS_URL", "OPENAI_API_KEY",
):
    os.environ.pop(key, None)

# Keep LangSmith tracing from trying to reach the network during tests
os.environ["LANGSMITH_ENDPOINT"] = "http://127.0.0.1:9"

# Disable LangSmith tracing entirely (runner calls setup_langsmith() at import time)
import config  # noqa: E402  (weekender/config.py; must be imported before runner)

config.setup_langsmith = lambda *args, **kwargs: None
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"


def tool_globals(tool):
    """Globals of the module that defines a LangChain tool (unwrapping @traceable)."""
    import inspect

    return inspect.unwrap(tool.func).__globals__
