"""I1 stage 2: RPC contract declaration table, codegen sync and params_model gates."""

from __future__ import annotations

import ast
import json
import re
import time

from scripts.sync_rpc_whitelist import (
    CONTRACT_JSON,
    RPC_SCHEMAS,
    RUST_RPC,
    TS_TYPES_PATH,
    check_contract,
    load_contract,
    render_ts_types,
    scan_api_defs,
    scan_python_registrations,
    scan_schema_classes,
)


def test_contract_is_single_source_for_python_rust_and_ts() -> None:
    contract = load_contract()
    regs = scan_python_registrations()

    assert set(contract) == set(regs)
    assert check_contract(regs, contract) is True

    for name, meta in contract.items():
        assert bool(meta.get("slow")) == regs[name]["slow"], name
        assert (meta.get("params_model") or None) == regs[name]["params_model"], name

    schema_classes = scan_schema_classes()
    for name, meta in contract.items():
        model = meta.get("params_model")
        if model:
            assert model in schema_classes, f"{name} references missing schema {model}"
        else:
            assert model is None

    api_defs = scan_api_defs()
    for name, info in api_defs.items():
        meta = contract[name]
        assert bool(meta.get("write")) == bool(info["write"]), name
        if meta.get("ts"):
            assert meta["ts"]["name"] == info["name"], name

    assert TS_TYPES_PATH.read_text(encoding="utf-8") == render_ts_types(contract)

    rust_text = RUST_RPC.read_text(encoding="utf-8")
    block = rust_text.split("static ALLOWED_PYTHON_METHODS", 1)[1].split("];", 1)[0]
    rust_names = set(re.findall(r'"(\w+)"', block))
    assert rust_names == set(contract)


def test_rpc_schemas_still_define_referenced_models() -> None:
    tree = ast.parse(RPC_SCHEMAS.read_text(encoding="utf-8"))
    names = {node.name for node in tree.body if isinstance(node, ast.ClassDef)}
    contract = load_contract()
    referenced = {meta["params_model"] for meta in contract.values() if meta.get("params_model")}
    assert referenced <= names
    assert CONTRACT_JSON.is_file()


def test_contract_keeps_slow_and_backend_only_metadata() -> None:
    contract = load_contract()
    slow = {name for name, meta in contract.items() if meta.get("slow")}
    assert {"save_api_config", "test_api_config", "llm_rewrite_stream", "digest_semantic_relations"} <= slow
    assert all(meta.get("frontend") for meta in contract.values() if meta.get("ts"))


def _call_router(router, method: str, params: dict | None = None) -> list[dict]:
    responses: list[dict] = []
    router.send_response = responses.append
    request = {"id": "r1", "method": method, "params": params if params is not None else {}}
    router.handle(request)
    deadline = time.monotonic() + 2.0
    while not responses and time.monotonic() < deadline:
        time.sleep(0.005)
    assert responses, f"no response for {method}"
    return responses


def test_new_params_models_reject_invalid_before_handler_and_preserve_extra_fields() -> None:
    from sidecar.rpc_router import RpcRouter
    from sidecar.rpc_schemas import (
        ChatConversationPinParams,
        CreateNoteFromDraftParams,
        FilePathParams,
        LlmRewriteApplyParams,
        SaveApiConfigParams,
        SemanticMaterializeRetryParams,
    )

    router = RpcRouter(send_response=lambda _r: None)
    calls: list[dict] = []

    def handler(params):
        calls.append(params)
        return {"success": True}

    cases = [
        ("delete_file", FilePathParams, {}, {"path": "   "}, {"path": 123}),
        (
            "llm_rewrite_apply",
            LlmRewriteApplyParams,
            {"file_path": "Notes/a.md"},
            {"file_path": "", "rewritten_text": "x"},
            {"file_path": "Notes/a.md", "rewritten_text": "  "},
        ),
        (
            "chat_conversation_pin",
            ChatConversationPinParams,
            {"pinned": True},
            {"id": ""},
            {"id": "chat_1", "pinned": {"bad": 1}},
        ),
        (
            "create_note_from_draft",
            CreateNoteFromDraftParams,
            {"title": "t"},
            {"title": "t", "content": 123},
        ),
        (
            "save_api_config",
            SaveApiConfigParams,
            {"temperature": {"bad": 1}},
            {"max_tokens": [1]},
        ),
        (
            "retry_semantic_materialize",
            SemanticMaterializeRetryParams,
            {},
            {"target_kind": "   ", "target_id": "x"},
        ),
    ]

    registered = []
    for idx, item in enumerate(cases):
        model_name = item[0]
        model = item[1]
        bad_payloads = item[2:]
        router.register(model_name, handler, params_model=model)
        registered.append((model_name, model, bad_payloads))
        for bad in bad_payloads:
            resp = _call_router(router, model_name, bad)[0]
            assert "error" in resp, (model_name, bad, resp)
            assert resp["error"]["code"] == "INVALID_PARAMS", (model_name, bad, resp)
            json.dumps(resp, ensure_ascii=False)

    assert calls == []

    # Valid payloads pass original params through untouched (extra fields preserved).
    valid_payload = {"id": "chat_1", "pinned": True, "unknown_extra": "keep"}
    router.register("chat_conversation_pin", handler, params_model=ChatConversationPinParams)
    resp = _call_router(router, "chat_conversation_pin", valid_payload)[0]
    assert resp["result"] == {"success": True}
    assert calls[-1] == valid_payload
    _ = registered
