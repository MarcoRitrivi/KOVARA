"""Parser di tool call in chiamate strutturate (master plan §6.1 punto 3).

Formati XML reali dei candidati (chat template GGUF letto da Hugging Face):

A) MiniCPM5:
  function name="get_weather"  ->  param name="citta"  ...  /function
B) MiniCPM-V e MiniCPM-OCR:
  tool_call wrapping con function=nome e parameter=nome su righe separate

Questo modulo converte il testo del modello in chiamate strutturate. NON
dimostra che la chiamata venga eseguita: l'esecuzione reale e' responsibility
del Core + Pi Agent e deve essere testata end-to-end su modello caricato.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

CDATA_RE = re.compile(r"<!\[CDATA\[(.*?)]]>", re.S)
FUNC_A_RE = re.compile(r"<function\s+name=\"([^\"]+)\">(.*?)</function>", re.S)
PARAM_A_RE = re.compile(r"<param\s+name=\"([^\"]+)\">(.*?)</param>", re.S)
TOOL_BLOCK_RE = re.compile(r"<tool_call>(.*?)</tool_call>", re.S)
FUNC_B_RE = re.compile(r"<function=([A-Za-z0-9_.\-]+)>(.*?)</function>", re.S)
PARAM_B_RE = re.compile(r"<parameter=([A-Za-z0-9_.\-]+)>\n?(.*?)\n?</parameter>", re.S)


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    source: str = "unknown"

    def to_openai(self) -> dict[str, Any]:
        return {
            "id": f"call_{self.name}",
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments},
        }


def _clean_value(raw: str) -> str:
    text = raw.strip()
    match = CDATA_RE.match(text)
    if match:
        return match.group(1)
    return text


def parse_mini_cpm(text: str) -> list[ToolCall]:
    calls: list[ToolCall] = []

    for name, body in FUNC_A_RE.findall(text or ""):
        args = {k: _clean_value(v) for k, v in PARAM_A_RE.findall(body)}
        calls.append(ToolCall(name=name, arguments=args, source="minicpm5_xml"))

    for block in TOOL_BLOCK_RE.findall(text or ""):
        for name, body in FUNC_B_RE.findall(block):
            args = {k: _clean_value(v) for k, v in PARAM_B_RE.findall(body)}
            calls.append(ToolCall(name=name, arguments=args, source="minicpm_v_xml"))

    return calls
