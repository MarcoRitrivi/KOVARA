"""Test del parser di tool call (formati XML reali dei candidati)."""

from core.toolcall import parse_mini_cpm

MINICPM5 = 'prova\n<function name="get_weather">\n<param name="citta">Roma</param>\n' \
           '<param name="giorno">oggi</param>\n</function>\n'

MINICPM5_CDATA = '<function name="write_note">\n<param name="testo">' \
                 '<![CDATA[riga1\nriga2 & <simbolo>]]></param>\n</function>'

MINICPM_V = "<tool_call>\n<function=get_weather>\n<parameter=citta>\nMilano\n</parameter>\n" \
            "</function>\n</tool_call>\n\n" \
            "<tool_call>\n<function=read_file>\n<parameter=path>\n/home/marco/prova.md\n</parameter>\n" \
            "</function>\n</tool_call>"


def test_minicpm5_diventa_chiamata_strutturata():
    calls = parse_mini_cpm(MINICPM5)
    assert len(calls) == 1
    assert calls[0].name == "get_weather"
    assert calls[0].arguments == {"citta": "Roma", "giorno": "oggi"}
    assert calls[0].source == "minicpm5_xml"


def test_cdata_preserva_contenuto():
    calls = parse_mini_cpm(MINICPM5_CDATA)
    assert calls[0].arguments["testo"] == "riga1\nriga2 & <simbolo>"


def test_minicpm_v_multipli():
    calls = parse_mini_cpm(MINICPM_V)
    assert {c.name for c in calls} == {"get_weather", "read_file"}
    weather = next(c for c in calls if c.name == "get_weather")
    assert weather.arguments == {"citta": "Milano"}


def test_testo_normale_non_produce_tool_call():
    assert parse_mini_cpm("Nessuna chiamata, risposta semplice.") == []
    assert parse_mini_cpm("") == []


def test_forma_openai():
    payload = parse_mini_cpm(MINICPM5)[0].to_openai()
    assert payload["type"] == "function"
    assert payload["function"]["name"] == "get_weather"
    assert payload["function"]["arguments"]["citta"] == "Roma"
