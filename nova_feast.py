"""Compare explicitly selected models in parallel."""
import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from nova_llm import chat_local, chat_openrouter, privacy_mode_active, SYSTEM_PROMPT


def parse_model(value):
    provider, sep, model = value.strip().partition(":")
    if not sep or provider not in {"local", "openrouter"} or not model.strip():
        raise ValueError("Use local:model or openrouter:model")
    return provider, model.strip()


def compare_one(spec, prompt):
    provider, model = parse_model(spec)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
    if provider == "local":
        return chat_local(messages, model, max_tokens=500)
    if privacy_mode_active():
        raise ValueError("Privacy Mode permits local models only")
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise ValueError("Configure OPENROUTER_API_KEY to use OpenRouter")
    return chat_openrouter(messages, model, key, max_tokens=500)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="append", required=True)
    parser.add_argument("--prompt", required=True)
    args = parser.parse_args()
    if not 1 <= len(args.model) <= 7:
        parser.error("Choose between one and seven models")
    for model in args.model:
        try:
            parse_model(model)
        except ValueError as exc:
            parser.error(str(exc))
    with ThreadPoolExecutor(max_workers=min(4, len(args.model))) as pool:
        jobs = {pool.submit(compare_one, model, args.prompt): model for model in args.model}
        for future in as_completed(jobs):
            model = jobs[future]
            try:
                answer = future.result()
            except Exception as exc:
                answer = "Error: " + str(exc)
            print("@NOVA_FEAST " + json.dumps({"model": model, "answer": answer}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
