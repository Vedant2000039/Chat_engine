import re


def estimate_tokens(content: str) -> int:
    """Return a fast, model-agnostic token estimate for storage and reporting."""
    return len(re.findall(r"\w+|[^\w\s]", content, flags=re.UNICODE))
