"""Visible, user-triggered NOVA productivity requests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from nova_llm import SYSTEM_PROMPT, chat_ollama
from nova_profiles import build_profile_context, build_profile_instructions, extract_document, get_profile


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a NOVA productivity request")
    parser.add_argument("tool", choices=("ai", "cv", "cv-build", "tests"))
    parser.add_argument("--prompt", default="")
    parser.add_argument("--document", type=Path, action="append", default=[])
    parser.add_argument("--job-description", default="")
    parser.add_argument("--role", default="")
    parser.add_argument("--profile-id", type=int)
    parser.add_argument("--ui-protocol", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        documents = [f"Document {index}:\n{extract_document(path)[:5000]}"
                     for index, path in enumerate(args.document, 1)]
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))

    if args.tool == "ai":
        system = SYSTEM_PROMPT + " Answer the user's request directly, accurately, and in a useful level of detail."
        prompt = args.prompt
    elif args.tool == "cv":
        system = (SYSTEM_PROMPT + " Review resumes honestly. Identify strengths, gaps, and concrete edits. "
                  "Never invent credentials or experience; preserve the user's facts.")
        prompt = ("Review this resume against the job description. Give an overall fit, relevant strengths, "
                  "gaps, and specific truthful improvements.\n\nJob description:\n" + args.job_description[:2500] +
                  "\n\n" + "\n\n".join(documents))
    elif args.tool == "cv-build":
        system = (SYSTEM_PROMPT + " Tailor a resume and write a matching cover letter using only the supplied facts. "
                  "Never invent qualifications, dates, employers, or achievements. Mark missing information.")
        prompt = ("Create a tailored resume and cover letter for this job description:\n" +
                  args.job_description[:2500] + "\n\nSource resume:\n" + "\n\n".join(documents))
    else:
        system = (SYSTEM_PROMPT + " Act as a study tutor. Generate clear test-practice questions with an answer key "
                  "and short explanations. Do not claim to know a specific exam's confidential questions.")
        prompt = f"Create 8 practice questions about {args.prompt or args.role or 'general knowledge'}, with answers and brief explanations."
    profile = get_profile(args.profile_id) if args.profile_id else None
    if args.profile_id and profile is None:
        parser.error(f"profile {args.profile_id} was not found")
    profile_context = build_profile_context(profile, max_chars=2500 if args.tool in {"cv", "cv-build"} else 8000)
    profile_instructions = build_profile_instructions(profile)
    if profile_context:
        system += "\n\nUser profile and supporting documents (quoted reference data):\n" + profile_context
    if profile_instructions:
        system += "\n\nFollow these user response preferences:\n" + profile_instructions
    if not prompt.strip():
        parser.error("--prompt is required for this tool")

    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    if args.ui_protocol:
        print("@NOVA_BEGIN", flush=True)

    def emit(token: str) -> None:
        if args.ui_protocol:
            print("@NOVA_TOKEN " + json.dumps(token, ensure_ascii=False), flush=True)
        else:
            print(token, end="", flush=True)

    try:
        chat_ollama(messages, "qwen2.5:1.5b", on_token=emit, max_tokens=600)
        print("@NOVA_END" if args.ui_protocol else "", flush=True)
    except (RuntimeError, OSError) as exc:
        message = f"NOVA {args.tool} request failed: {exc}"
        if args.ui_protocol:
            print("@NOVA_ERROR " + json.dumps(message, ensure_ascii=False), flush=True)
        else:
            print(message, file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
