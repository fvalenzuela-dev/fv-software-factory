"""Unit tests for ``traces_tokens``: usage read from Claude Code transcripts (JSONL).

The transcripts are written by each test in ``tmp_path`` with the shape observed in real
sessions: one ``assistant`` entry per content block, repeated ``message.id`` values with
the same ``usage`` and ``isSidechain`` marking sub-agent entries.
"""

import json

import pytest

import traces_tokens

MODEL = "claude-opus-5-5"


def assistant(message_id, usage, blocks=None, sidechain=False, model=MODEL):
    message = {"id": message_id, "model": model, "content": blocks or []}
    if usage is not None:
        message["usage"] = usage
    return {"type": "assistant", "isSidechain": sidechain, "message": message}


def usage(input_tokens=0, output_tokens=0, cache_read=0, cache_creation=0):
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_input_tokens": cache_read,
        "cache_creation_input_tokens": cache_creation,
    }


def tool_use(tool_use_id):
    return {"type": "tool_use", "id": tool_use_id, "name": "Bash", "input": {}}


def write_transcript(path, entries, trailing_newline=True):
    text = "\n".join(
        entry if isinstance(entry, str) else json.dumps(entry) for entry in entries
    )
    path.write_text(text + ("\n" if trailing_newline else ""), encoding="utf-8")
    return str(path)


def test_sums_the_four_components_over_two_turns(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [
            assistant("m1", usage(1, 10, 100, 1000)),
            assistant("m2", usage(2, 20, 200, 2000)),
        ],
    )

    summary = traces_tokens.read_usage(path)

    assert summary.input_tokens == 3
    assert summary.output_tokens == 30
    assert summary.cache_read_tokens == 300
    assert summary.cache_creation_tokens == 3000


def test_counts_a_repeated_message_id_once(tmp_path):
    same = usage(2, 271, 0, 20128)
    path = write_transcript(
        tmp_path / "t.jsonl",
        [assistant("m1", same), assistant("m1", same), assistant("m1", same)],
    )

    summary = traces_tokens.read_usage(path)

    assert (summary.input_tokens, summary.output_tokens) == (2, 271)
    assert summary.cache_creation_tokens == 20128


def test_repeated_message_id_keeps_the_latest_usage(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [assistant("m1", usage(2, 5)), assistant("m1", usage(2, 271))],
    )

    assert traces_tokens.read_usage(path).output_tokens == 271


def test_entries_without_message_id_are_each_counted(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [assistant(None, usage(1, 1)), assistant(None, usage(1, 1))],
    )

    assert traces_tokens.read_usage(path).input_tokens == 2


def test_context_tokens_is_the_last_valid_turn_not_a_sum(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [
            assistant("m1", usage(1, 10, 100, 1000)),
            assistant("m2", usage(2, 20, 200, 2000)),
            assistant("m3", None),
        ],
    )

    summary = traces_tokens.read_usage(path)

    assert summary.context_tokens == 2 + 200 + 2000


def test_context_tokens_does_not_count_a_large_output(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [assistant("m1", usage(1, 99999, 10, 100))])

    assert traces_tokens.read_usage(path).context_tokens == 1 + 10 + 100


def test_context_tokens_is_none_without_any_usage(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [assistant("m1", None)])

    assert traces_tokens.read_usage(path).context_tokens is None


def test_sidechain_entries_are_not_summed_by_default(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [
            assistant("m1", usage(1, 10), [tool_use("main-1")]),
            assistant("m2", usage(500, 500), [tool_use("side-1")], sidechain=True),
        ],
    )

    summary = traces_tokens.read_usage(path)

    assert (summary.input_tokens, summary.output_tokens) == (1, 10)
    assert summary.tool_use_ids == ["main-1"]


def test_sidechain_entries_are_summed_when_reading_a_subagent_transcript(tmp_path):
    path = write_transcript(
        tmp_path / "agent.jsonl",
        [assistant("m1", usage(7, 70), [tool_use("side-1")], sidechain=True)],
    )

    summary = traces_tokens.read_usage(path, include_sidechain=True)

    assert (summary.input_tokens, summary.output_tokens) == (7, 70)
    assert summary.tool_use_ids == ["side-1"]


def test_user_and_other_entry_types_are_ignored(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [
            {"type": "user", "message": {"role": "user", "content": "hi", "usage": usage(9, 9)}},
            {"type": "attachment"},
            assistant("m1", usage(1, 1)),
        ],
    )

    assert traces_tokens.read_usage(path).input_tokens == 1


def test_broken_empty_and_oddly_typed_lines_are_skipped(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [
            "{not json",
            "",
            "[1, 2, 3]",
            '"just a string"',
            "null",
            json.dumps({"type": "assistant", "message": "not a dict"}),
            json.dumps({"type": "assistant", "message": {"id": "x", "usage": "nope"}}),
            json.dumps(assistant("m0", {"input_tokens": "5", "output_tokens": True})),
            json.dumps(
                {"type": "assistant", "message": {"id": "c", "usage": usage(1, 1), "content": 5}}
            ),
            assistant("m1", usage(3, 4)),
        ],
    )

    summary = traces_tokens.read_usage(path)

    assert (summary.input_tokens, summary.output_tokens) == (4, 5)


def test_non_utf8_bytes_do_not_fail_the_read(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_bytes(b"\xff\xfe broken\n" + json.dumps(assistant("m1", usage(1, 1))).encode() + b"\n")

    assert traces_tokens.read_usage(str(path)).input_tokens == 1


def test_missing_file_returns_an_empty_summary(tmp_path):
    summary = traces_tokens.read_usage(str(tmp_path / "missing.jsonl"))

    assert summary.input_tokens == 0
    assert summary.output_tokens == 0
    assert summary.cache_read_tokens == 0
    assert summary.cache_creation_tokens == 0
    assert summary.context_tokens is None
    assert summary.tool_uses == 0
    assert summary.tool_use_ids == []
    assert summary.model is None
    assert summary.offset == 0


def test_directory_instead_of_file_returns_an_empty_summary(tmp_path):
    summary = traces_tokens.read_usage(str(tmp_path))

    assert summary.input_tokens == 0
    assert summary.offset == 0


def test_reading_from_an_offset_counts_only_what_is_new(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [assistant("m1", usage(1, 10))])
    first = traces_tokens.read_usage(path)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(assistant("m2", usage(2, 20))) + "\n")

    second = traces_tokens.read_usage(path, first.offset)

    assert (first.input_tokens, first.output_tokens) == (1, 10)
    assert (second.input_tokens, second.output_tokens) == (2, 20)
    assert second.offset == (tmp_path / "t.jsonl").stat().st_size


def test_reading_at_the_end_returns_nothing_and_keeps_the_offset(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [assistant("m1", usage(1, 10))])
    first = traces_tokens.read_usage(path)

    again = traces_tokens.read_usage(path, first.offset)

    assert again.input_tokens == 0
    assert again.context_tokens is None
    assert again.offset == first.offset


def test_offset_beyond_the_file_rereads_from_the_start(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [assistant("m1", usage(1, 10))])
    size = (tmp_path / "t.jsonl").stat().st_size

    summary = traces_tokens.read_usage(path, size + 1000)

    assert (summary.input_tokens, summary.output_tokens) == (1, 10)
    assert summary.offset == size


def test_negative_offset_is_treated_as_zero(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [assistant("m1", usage(1, 10))])

    assert traces_tokens.read_usage(path, -5).input_tokens == 1


def test_half_written_last_line_is_not_counted_and_offset_stays_before_it(tmp_path):
    complete = json.dumps(assistant("m1", usage(1, 10))) + "\n"
    partial = json.dumps(assistant("m2", usage(2, 20)))[:25]
    path = tmp_path / "t.jsonl"
    path.write_text(complete + partial, encoding="utf-8")

    summary = traces_tokens.read_usage(str(path))

    assert (summary.input_tokens, summary.output_tokens) == (1, 10)
    assert summary.offset == len(complete.encode("utf-8"))


def test_line_completed_later_is_counted_on_the_next_read(tmp_path):
    first_line = json.dumps(assistant("m1", usage(1, 10)))
    second_line = json.dumps(assistant("m2", usage(2, 20)))
    path = tmp_path / "t.jsonl"
    path.write_text(first_line + "\n" + second_line[:30], encoding="utf-8")
    first = traces_tokens.read_usage(str(path))
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(second_line[30:] + "\n")

    second = traces_tokens.read_usage(str(path), first.offset)

    assert (second.input_tokens, second.output_tokens) == (2, 20)


def test_offset_counts_bytes_not_characters(tmp_path):
    line = json.dumps(assistant("m1", usage(1, 10), [{"type": "text", "text": "ñandú"}]), ensure_ascii=False)
    path = tmp_path / "t.jsonl"
    path.write_text(line + "\n", encoding="utf-8")

    summary = traces_tokens.read_usage(str(path))

    assert summary.offset == len((line + "\n").encode("utf-8"))


def test_tool_use_ids_are_listed_in_order_without_duplicates(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [
            assistant("m1", usage(1, 1), [tool_use("tu1"), tool_use("tu2")]),
            assistant("m1", usage(1, 1), [tool_use("tu2")]),
            assistant("m2", usage(1, 1), [{"type": "text", "text": "x"}, tool_use("tu3")]),
            assistant("m3", usage(1, 1), [{"type": "tool_use", "id": 5}, "junk", tool_use("")]),
        ],
    )

    summary = traces_tokens.read_usage(path)

    assert summary.tool_use_ids == ["tu1", "tu2", "tu3"]
    assert summary.tool_uses == 3


def test_model_is_the_one_of_the_last_assistant_message(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl",
        [
            assistant("m1", usage(1, 1), model="claude-a"),
            assistant("m2", usage(1, 1), model="claude-b"),
            assistant("m3", usage(1, 1), model=None),
        ],
    )

    assert traces_tokens.read_usage(path).model == "claude-b"


def test_negative_token_values_count_as_zero(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [assistant("m1", usage(-5, 10))])

    summary = traces_tokens.read_usage(path)

    assert (summary.input_tokens, summary.output_tokens) == (0, 10)


def test_read_agent_meta_reads_the_neighbour_of_the_transcript(tmp_path):
    transcript = tmp_path / "agent-abc.jsonl"
    transcript.write_text("")
    (tmp_path / "agent-abc.meta.json").write_text(
        json.dumps(
            {
                "agentType": "harness:reviewer",
                "description": "Review demo",
                "toolUseId": "toolu_01",
                "model": MODEL,
            }
        )
    )

    meta = traces_tokens.read_agent_meta(str(transcript))

    assert meta.agent_type == "harness:reviewer"
    assert meta.description == "Review demo"
    assert meta.tool_use_id == "toolu_01"
    assert meta.model == MODEL


def test_read_agent_meta_accepts_the_meta_path_itself(tmp_path):
    meta_path = tmp_path / "agent-abc.meta.json"
    meta_path.write_text(json.dumps({"agentType": "planner"}))

    meta = traces_tokens.read_agent_meta(str(meta_path))

    assert meta.agent_type == "planner"
    assert meta.description is None
    assert meta.tool_use_id is None


def test_read_agent_meta_missing_file_returns_none(tmp_path):
    assert traces_tokens.read_agent_meta(str(tmp_path / "agent-x.jsonl")) is None


def test_read_agent_meta_broken_json_returns_none(tmp_path):
    (tmp_path / "agent-x.meta.json").write_text("{broken")

    assert traces_tokens.read_agent_meta(str(tmp_path / "agent-x.jsonl")) is None


def test_read_agent_meta_non_object_returns_none(tmp_path):
    (tmp_path / "agent-x.meta.json").write_text("[1, 2]")

    assert traces_tokens.read_agent_meta(str(tmp_path / "agent-x.jsonl")) is None


def test_read_agent_meta_ignores_fields_that_are_not_text(tmp_path):
    (tmp_path / "agent-x.meta.json").write_text(
        json.dumps({"agentType": 5, "description": ["x"], "toolUseId": "toolu_9"})
    )

    meta = traces_tokens.read_agent_meta(str(tmp_path / "agent-x.jsonl"))

    assert meta.agent_type is None
    assert meta.description is None
    assert meta.tool_use_id == "toolu_9"


def tool_result(tool_use_id, content, is_error=True):
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
    if is_error is not None:
        block["is_error"] = is_error
    return {"type": "user", "message": {"role": "user", "content": [block]}}


def test_read_tool_errors_returns_the_text_of_an_error_result_by_id(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl", [tool_result("t1", "Bloqueado por el harness: x"), tool_result("t2", "y")]
    )

    errors = traces_tokens.read_tool_errors(path, ["t1"])

    assert errors == {"t1": "Bloqueado por el harness: x"}


def test_read_tool_errors_joins_the_text_blocks_of_a_list_content(tmp_path):
    content = [{"type": "text", "text": "first"}, {"type": "image"}, {"type": "text", "text": "second"}]
    path = write_transcript(tmp_path / "t.jsonl", [tool_result("t1", content)])

    errors = traces_tokens.read_tool_errors(path, ["t1"])

    assert errors == {"t1": "first\nsecond"}


@pytest.mark.parametrize("is_error", [False, None, "true", 1])
def test_read_tool_errors_ignores_results_that_are_not_flagged_as_errors(tmp_path, is_error):
    path = write_transcript(tmp_path / "t.jsonl", [tool_result("t1", "fine", is_error=is_error)])

    assert traces_tokens.read_tool_errors(path, ["t1"]) == {}


def test_read_tool_errors_ignores_ids_that_were_not_asked_for(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [tool_result("other", "boom")])

    assert traces_tokens.read_tool_errors(path, ["t1"]) == {}


def test_read_tool_errors_ignores_error_blocks_outside_user_entries(tmp_path):
    entry = tool_result("t1", "boom")
    entry["type"] = "assistant"
    path = write_transcript(tmp_path / "t.jsonl", [entry])

    assert traces_tokens.read_tool_errors(path, ["t1"]) == {}


def test_read_tool_errors_survives_broken_lines_and_odd_shapes(tmp_path):
    odd = [
        "{not json", "[]", {"type": "user"}, {"type": "user", "message": "text"},
        {"type": "user", "message": {"content": "text"}}, {"type": "user", "message": {"content": ["x", 3]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "is_error": True}]}},
        tool_result("t1", {"unexpected": "shape"}),
        tool_result("t2", "real reason"),
    ]
    path = write_transcript(tmp_path / "t.jsonl", odd)

    errors = traces_tokens.read_tool_errors(path, ["t1", "t2"])

    assert errors == {"t1": "", "t2": "real reason"}


def test_read_tool_errors_of_a_missing_or_unreadable_file_is_empty(tmp_path):
    assert traces_tokens.read_tool_errors(str(tmp_path / "missing.jsonl"), ["t1"]) == {}
    assert traces_tokens.read_tool_errors(str(tmp_path), ["t1"]) == {}


def test_read_tool_errors_without_ids_is_empty(tmp_path):
    path = write_transcript(tmp_path / "t.jsonl", [tool_result("t1", "boom")])

    assert traces_tokens.read_tool_errors(path, []) == {}


def test_read_tool_errors_skips_other_blocks_of_the_same_message_before_the_result(tmp_path):
    entry = tool_result("t1", "boom")
    entry["message"]["content"].insert(0, {"type": "text", "text": "before"})
    entry["message"]["content"].insert(1, {"type": "tool_result", "tool_use_id": "t0", "content": "fine"})
    path = write_transcript(tmp_path / "t.jsonl", [entry])

    errors = traces_tokens.read_tool_errors(path, ["t1"])

    assert errors == {"t1": "boom"}


def test_read_tool_errors_keeps_the_first_error_of_an_id_and_stops_reading_there(tmp_path):
    path = write_transcript(
        tmp_path / "t.jsonl", [tool_result("t1", "first"), tool_result("t1", "second")]
    )

    errors = traces_tokens.read_tool_errors(path, ["t1"])

    assert errors == {"t1": "first"}


def test_read_tool_errors_reads_the_real_shape_of_a_blocked_call_once_per_id(tmp_path):
    """Characterization: ``claude -p`` repeats the result in an ``api-request-blob`` entry."""
    message = 'PreToolUse:Read hook error: [python3 "/opt/hook.py"]: Bloqueado por el harness: x'
    block = {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": message}
    blob = {"type": "api-request-blob", "message": {"role": "user", "content": [block]}}
    user = {
        "type": "user", "toolDenialKind": "hook", "permissionDecision": "deny",
        "toolUseResult": message, "message": {"role": "user", "content": [block]},
    }
    path = write_transcript(tmp_path / "t.jsonl", [blob, user])

    errors = traces_tokens.read_tool_errors(path, ["t1"])

    assert errors == {"t1": message}
