# LOUI

**Pronunciation:** “Louie”.

LOUI is a Windows-focused hybrid online/offline AI assistant with a bounded agent loop and a native PySide6 desktop interface.

## Current capabilities

- **Intelligence:** OpenAI Responses API and local Ollama provider with online/offline routing.
- **Agent loop:** bounded model → tool → model cycles with registered tools only.
- **Project files:** list, read and create files inside the LOUI workspace.
- **Computer files:** discover mounted local drives, browse folders and read supported UTF-8 text/code files.
- **File changes:** create/edit supported text files, move individual files and delete individual files across available drives, with a separate desktop confirmation for each action.
- **Safety:** protected Windows/application/credential folders are excluded; file writes are limited to 128 KB; destination folders must already exist; overwrite is opt-in; move refuses to overwrite; deletion never removes folders.
- **Audit:** tool execution decisions and outcomes are recorded.
- **Desktop UI:** streamed replies, tool status notices and Yes/No permission prompts.

## Run the desktop app

From the `LOUI` directory, with dependencies installed:

```powershell
python -m app.main
```

Configure an OpenAI API key in the local `.env` file as `OPENAI_API_KEY=...`, or configure and run Ollama for local responses. Never commit your `.env` file.

## Current limitations

- File content reading/writing currently supports selected text and code formats, not arbitrary binary documents or media.
- Local-drive discovery is limited to mounted drive roots visible to the Windows user running LOUI.
- LOUI does not have unrestricted shell access, administrator access, or permission to modify Windows system/security areas.
- Voice, vision, browser/computer automation and persistent memory workflows are not yet connected to the desktop chat.
- Conversation history is currently held in memory only.

Every elevated file action requires approval in the desktop UI. Declining or not responding to a prompt cancels that action.
