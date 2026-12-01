# ChatGPT History Cleaner

A simple CLI tool for browsing and searching your ChatGPT history with fzf-like navigation, previewing conversations, and deleting multiple chats at once.

## Installation

Install dependencies:

```bash
pip install .
```

Start any Chromium-based browser (Chrome, Edge, Vivaldi, etc.) with `--remote-debugging-port=9222` and sign in to ChatGPT in that browser.

Run script:

```
python script.py
```

The script connects through Playwright using the existing browser profile.

To use a debugging port other than 9222 in the script, specify it with `--port`:

```
python script.py --port 9333
```

Keep a ChatGPT tab open in that profile before running the script.

> [!WARNING]
> The debugging port provides access to the browser and its session. Do not expose it to other devices or untrusted applications.

## Usage
The chat list appears on the left and a preview of the selected chat's active branch appears on the right. Type to search the chat list.

### Keyboard shortcuts

- **Up / Down:** Navigate the chat list.
- **Ctrl+Space:** Select or deselect a chat.
- **Page Up / Page Down:** Scroll the preview. On Mac keyboards, use **Fn+Up / Fn+Down**; your terminal and tmux must pass these keys through.
- **Ctrl+D / Enter:** Review selected chats for deletion. Confirm with `y`; pressing Enter or giving any other answer cancels deletion.
- **Esc / Ctrl+C:** Cancel and exit.
