# ChatGPT History Cleaner

A simple CLI tool for browsing and searching your ChatGPT history with fzf-like navigation, previewing conversations, and deleting multiple chats at once.

## Installation and usage

```bash
pip install -r requirements.txt
python script.py
```

To override the default debugging port, `9222`, use `--port <value>`, where `<value>` matches the browser’s `--remote-debugging-port` value:

```
python script.py --port 9333
```

Start Vivaldi with `--remote-debugging-port=9222` and sign in to ChatGPT in that browser. The program connects to `http://localhost:9222` through Playwright, using the existing browser profile. Keep a ChatGPT tab open in that profile before starting the program. If none is found, the program asks you to open one and sign in before continuing. The browser and its tabs remain open after the program exits.

The debugging port provides access to the browser and its session. Do not expose it to other devices or untrusted applications.

The chat list appears on the left and a preview of the selected chat's active branch appears on the right. Type to search the chat list.

## Keyboard shortcuts

- **Up / Down:** Navigate the chat list.
- **Ctrl+Space:** Select or deselect a chat.
- **Page Up / Page Down:** Scroll the preview. On Mac keyboards, use **Fn+Up / Fn+Down**; your terminal and tmux must pass these keys through.
- **Ctrl+D / Enter:** Review selected chats for deletion. Confirm with `y`; pressing Enter or giving any other answer cancels deletion.
- **Esc / Ctrl+C:** Cancel and exit.

An interactive terminal and access to ChatGPT's internal API are required. The API format and authentication requirements may change, and the service may reject requests.
