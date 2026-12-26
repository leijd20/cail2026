"""Run the competition algorithm on a local file. No submission API is used."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from zipfile import BadZipFile

from .archive import encode, read_draft, write_new
from .pipeline import finish
from .schema import load_contracts


def main(argv=None):
    parser = argparse.ArgumentParser(description="CAIL 2026 合同审查复赛")
    parser.add_argument("--input", type=Path, required=True, help="复赛合同 JSONL")
    parser.add_argument("--output", type=Path, required=True, help="写入新的预测 ZIP")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--draft", type=Path, help="读取已有草稿 ZIP，跳过所有模型调用")
    mode.add_argument("--save-draft", type=Path, help="额外保存一份可重放的模型草稿 ZIP")
    parser.add_argument("--workers", type=int, default=1, help="并发合同数，默认串行")
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers must be positive")
    if args.save_draft and args.save_draft.resolve() == args.output.resolve():
        parser.error("Choose separate paths for the draft and the final output")
    if any(p and p.exists() for p in (args.save_draft, args.output)):
        parser.error("Destination already exists. Choose a new file.")
    docs = load_contracts(args.input)
    if any("review_party" not in d for d in docs):
        raise ValueError("Rematch contracts require review_party")
    if args.draft:
        packets = read_draft(args.draft, docs)
        drafts = [packets[d["contract_id"]] for d in docs]
    else:
        from .generation import draft
        from .model import config

        config()
        drafts = []
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for i, packet in enumerate(pool.map(draft, docs), 1):
                drafts.append(packet)
                print(f"审查进度 {i}/{len(docs)}", flush=True)
        if args.save_draft:
            write_new(args.save_draft, encode(docs, drafts))
    predictions = [finish(doc, packet) for doc, packet in zip(docs, drafts, strict=True)]
    body = encode(docs, predictions)
    write_new(args.output, body)
    print(f"已校验 {len(docs)} 份合同，输出 SHA-256 {sha256(body).hexdigest()}")


if __name__ == "__main__":
    try:
        main()
    except (
        BadZipFile,
        KeyError,
        TypeError,
        AssertionError,
        OSError,
        ValueError,
        RuntimeError,
    ) as exc:
        # Exceptions from a model or the schema may contain raw contract fragments.
        error = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        raise SystemExit(f"审查未完成 ({error})。请核对输入、输出路径和自部署模型配置。") from None
