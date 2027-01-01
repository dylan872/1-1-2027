"""Ask Claude whether the API key works, through the same connection the pages use.

start.ps1 runs this before starting aret. It is free and sends only the word "hello".
Prints "works", "refused: <reason>" or "unknown: <reason>". Never prints the key.
"""

import anthropic

from app.summarise import MODEL, SummaryError, claude_reason, make_client


def check() -> str:
    try:
        make_client().messages.count_tokens(model=MODEL, messages=[{"role": "user", "content": "hello"}])
    except SummaryError as error:
        return f"refused: {error}"
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
        return f"refused: {claude_reason(error)}"
    except anthropic.APIStatusError as error:
        return f"unknown: {claude_reason(error)}"
    except anthropic.APIConnectionError:
        return "unknown: could not reach Claude"
    return "works"


if __name__ == "__main__":
    print(check())
