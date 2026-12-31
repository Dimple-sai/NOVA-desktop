# NOVA desktop copilot

## Run on Windows
Install Python 3.12 (64-bit), then run from this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe nova_overlay.py
```

For local AI install and start Ollama, then run `ollama pull qwen2.5:1.5b`.
Screen Q&A with local models also needs `ollama pull qwen2.5vl:3b`.
Whisper downloads its selected model on first use. To use OpenRouter, put
OPENROUTER_API_KEY in a private .env next to the application. Privacy Mode
forces local inference.

## Workflows
- Start a Copilot session with a profile and manual or automatic answers.
  Tools > Compact Copilot opens a small always-on-top window.
- Screen Q&A captures a selected monitor or visible window on request.
- Notetaker summarizes a saved transcript. Enable **Save encrypted audio for
  replay** during session setup to keep audio, then use Tools > Replay saved audio.
- AI Feast compares up to seven explicitly selected local or OpenRouter models.
  Each selected provider receives the prompt. Cloud models require a key.
- Magic CV can review a resume or tailor a resume and cover letter to a job.
- Tests Practice supports a topic or a visible practice question.
- Dictation and Ghost Typing are user-triggered tools.
- Tools > Add a Friend supports encrypted LAN chat, optional live audio and
  optional transcript sharing. Both participants need NOVA on the same private
  network. Share invitation codes privately. Audio may cause feedback if the
  receiving speakers are captured by system audio.
- Remote Desktop shares the primary screen with another NOVA instance on the
  same private network. The host must explicitly enable click and text control.
  Disconnect to revoke access. The viewer can click and type plain text.
- Tools > Read answer aloud uses Windows speech or optional ElevenLabs speech.
  Enable automatic speech only when desired. Audio uses the Windows default
  output and may be captured by system audio.

## Optional voice cloning
Set ELEVENLABS_API_KEY in the private .env file. Open Read answer aloud >
Configure cloud voice to enter an existing voice ID or upload an authorized
sample to ElevenLabs for an instant clone. Creating a clone uploads the sample
and may incur charges. Cloud speech sends response text to ElevenLabs and may
use credits. Privacy Mode blocks cloud voice requests. Use only your own voice
or a voice with explicit permission. NOVA does not configure virtual audio
cables or route speech directly into a meeting microphone.

## Network and privacy
LAN invitations contain a session secret and certificate fingerprint. Each
session uses TLS with certificate pinning. Invitations grant access to the
session, so share them privately and disconnect when finished. Network
firewalls may require an administrator to authorize the application. No
internet relay or browser viewer is included. Screen sharing and audio
recording require the relevant participants' consent. Saved audio is encrypted
for the current user. Retention cleanup applies to NOVA-managed artifacts.

## Build and test
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\build_windows.ps1
```
The portable build is under dist\NOVA. Keep the entire directory together.
User data in the packaged build lives under %LOCALAPPDATA%\NOVA.

Automated tests use synthetic audio, mocked models and a local TLS connection.
Real devices, cloud credentials, voice verification and multi-machine networking
require testing in the target environment.

## Groq fast cloud chat
For source runs, put your key in the private .env file beside nova_llm.py.
Set GROQ_API_KEY=your_key and NOVA_AI_PROVIDER=groq, then restart NOVA.
The default model is openai/gpt-oss-20b; override with NOVA_GROQ_MODEL.
For the portable Windows build, create %LOCALAPPDATA%\NOVA\.env with the
same settings. Keep the key private. Groq receives chat text over the internet.
Privacy Mode forces local inference. Screen Q&A uses local Ollama when Groq
is selected, so install the local vision model for that feature.
