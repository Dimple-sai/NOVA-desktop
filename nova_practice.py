"""Interactive, user-facing mock interview practice with feedback."""

from __future__ import annotations

import argparse
import json

from nova_llm import SYSTEM_PROMPT, active_model_description, chat_ollama
from nova_profiles import build_profile_context, build_profile_instructions, get_profile


def main() -> None:
    parser = argparse.ArgumentParser(description="Practice an interview with NOVA")
    parser.add_argument("--role", default="general role", help="job or interview role to practice for")
    parser.add_argument("--profile-id", type=int, help="optional local profile context")
    parser.add_argument("--ui-protocol", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    profile = get_profile(args.profile_id) if args.profile_id else None
    profile_context = build_profile_context(profile, max_chars=5000)
    profile_instructions = build_profile_instructions(profile)
    messages: list[dict] = [
        {
            "role": "system",
            "content": (
                SYSTEM_PROMPT
                + " You are an interview practice coach. Conduct a realistic practice interview for the role: "
                + args.role
                + ". Ask exactly one interview question at a time. After each candidate response, give brief, "
                "constructive feedback grounded in what they actually said, then ask the next question. Never invent "
                "the candidate's experience or write a deceptive answer for them. Encourage them to use true examples. "
                "Keep each turn under 120 words."
                + ("\nUse this user-provided profile context when tailoring questions, without assuming anything beyond it:\n" + profile_context if profile_context else "")
                + ("\nFollow these user-provided coaching preferences:\n" + profile_instructions if profile_instructions else "")
            ),
        }
    ]

    def ask_nova(prompt: str) -> None:
        messages.append({"role": "user", "content": prompt})
        if args.ui_protocol:
            print("@NOVA_BEGIN", flush=True)

        def emit_token(token: str) -> None:
            if args.ui_protocol:
                print("@NOVA_TOKEN " + json.dumps(token, ensure_ascii=False), flush=True)
            else:
                print(token, end="", flush=True)

        try:
            answer = chat_ollama(messages, "qwen2.5:1.5b", on_token=emit_token)
            messages.append({"role": "assistant", "content": answer})
            if len(messages) > 11:
                messages[:] = [messages[0], *messages[-10:]]
            if args.ui_protocol:
                print("@NOVA_END", flush=True)
            else:
                print()
        except RuntimeError as exc:
            if args.ui_protocol:
                print("@NOVA_ERROR " + json.dumps(str(exc), ensure_ascii=False), flush=True)
            else:
                print(f"NOVA error: {exc}")
            raise SystemExit(1) from exc

    if not args.ui_protocol:
        print(f"Practice interview for {args.role} using {active_model_description('qwen2.5:1.5b')}.")
        print("Answer each question in your own words. Enter /quit to finish.")
    ask_nova("Begin the practice interview with a short greeting and the first question.")

    while True:
        try:
            answer = input() if args.ui_protocol else input("Your answer (or /quit): ")
            answer = answer.strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if answer.lower() in {"/quit", "/exit"}:
            break
        if not answer:
            continue
        ask_nova("The candidate's answer is:\n" + answer + "\nGive feedback and ask the next question.")


if __name__ == "__main__":
    main()
