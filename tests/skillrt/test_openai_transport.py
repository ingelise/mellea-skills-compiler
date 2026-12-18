"""OpenAI-compatible transport request shape."""

from skillrt._transport import OpenAITransport


class _Capture:
    def __init__(self):
        self.body = None

    def post(self, url, json):
        self.body = json

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return {"choices": [{"message": {"content": "{}"}}]}

        return R()


def test_structured_output_is_strict_like_mellea():
    transport = OpenAITransport(base_url="http://x/v1", api_key="k")
    transport._client = _Capture()
    transport.chat([{"role": "user", "content": "hi"}], model="m", schema={"title": "T", "type": "object"}, options={})
    schema = transport._client.body["response_format"]["json_schema"]
    assert schema["strict"] is True and schema["name"] == "T"


def test_no_response_format_without_a_schema():
    transport = OpenAITransport(base_url="http://x/v1", api_key="k")
    transport._client = _Capture()
    transport.chat([{"role": "user", "content": "hi"}], model="m", schema=None, options={})
    assert "response_format" not in transport._client.body
