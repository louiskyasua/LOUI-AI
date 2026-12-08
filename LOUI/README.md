# LOUI

**Pronunciation:** “Louie”.

LOUI is a Windows-focused hybrid online/offline AI assistant with a bounded agent loop and a native PySide6 desktop interface.

## Current capabilities

- **Intelligence:** OpenAI Responses API and local Ollama provider with online/offline routing.
- **Agent loop:** bounded model → tool → model cycles with registered tools only.
- **Project files:** list, read and create files inside the LOUI workspace.
- **Computer files:** discover mounted local drives, browse folders and read supported UTF-8 text/code files.
- **File changes:** create/edit supported text files, move individual files and delete individual files across available drives, with a separate desktop confirmation for each action.
- **Background desktop:** Windows system-tray menu, close-to-tray behavior, floating always-on-top animated anime football mascot, and optional launch-at-sign-in.
- **Persistent memory:** recent chat turns and user-approved personal facts are saved locally in `data/memory/loui.db`. Use **Manage memories** to review, add or delete personal facts; **Clear memory** clears conversation history separately.
- **Safety:** protected Windows/application/credential folders are excluded; file writes are limited to 128 KB; destination folders must already exist; overwrite is opt-in; move refuses to overwrite; deletion never removes folders.
- **Voice:** calm, slower adult male text-to-speech (prefers an installed Microsoft David/other identifiable male voice), with a Stop speaking control, plus opt-in local wake-word detection for “LOUI”. After the wake word, LOUI transcribes the next spoken command and sends it through the normal chat pipeline. The microphone is active only while the wake-word toggle is enabled; audio is processed locally and is not saved or uploaded. If no male voice is installed, LOUI explains how to add one in Windows Speech settings.
- **Audit:** tool execution decisions and outcomes are recorded.

## Run the desktop app

From the `LOUI` directory, with dependencies installed:

```powershell
python -m app.main
```

LOUI opens its chat and floating mascot. Closing the chat hides it to the system tray rather than stopping the assistant. Click the floating mascot or use the tray menu to reopen the chat. Use **Quit LOUI** in the tray menu to fully stop it.

To launch LOUI automatically when signing in to Windows, right-click/open the LOUI tray menu and enable **Launch at Windows sign-in**. This is opt-in and can be disabled from the same menu.

Configure an OpenAI API key in the local `.env` file as `OPENAI_API_KEY=...`, or configure and run Ollama for local responses. Never commit your `.env` file.

## Current limitations

- File content reading/writing supports selected text and code formats, not arbitrary binary documents or media.
- Local-drive discovery is limited to mounted drive roots visible to the Windows user running LOUI.
- LOUI does not have unrestricted shell access, administrator access, or permission to modify Windows system/security areas.
- Natural conversation turn-taking and a settings panel for changing voice/rate are not yet implemented. Vision, full browser automation and background task scheduling are also not yet connected to the desktop chat.
- Memory stores recent conversation turns and user-approved personal facts locally; semantic recall and automatic memory extraction are future work.

Every elevated file action requires approval in the desktop UI. Declining or not responding to a prompt cancels that action.
