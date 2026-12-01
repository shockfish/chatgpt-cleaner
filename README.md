# ChatGPT History Cleaner

## Installation and usage

```bash
pip install -r requirements.txt
python script.py
```

Start Vivaldi with `--remote-debugging-port=9222` and sign in to ChatGPT in that browser. The program connects to `http://localhost:9222` through Playwright, using the existing browser profile. Keep a ChatGPT tab open in that profile before starting the program. If none is found, the program asks you to open one and sign in before continuing. The browser and its tabs remain open after the program exits.

The debugging port provides access to the browser and its session. Do not expose it to other devices or untrusted applications.

The chat list appears on the left and a preview of the selected chat's active branch appears on the right. Type to search, use the arrow keys to navigate, and press Ctrl+Space to select chats. Use Page Up/Page Down to scroll the preview, Ctrl+D or Enter to review the selected chats for deletion, and Esc to cancel. Confirm deletion with `y`; pressing Enter or giving any other answer cancels it. Ctrl+D works in terminal applications on macOS, Windows, and Linux.

An interactive terminal and access to ChatGPT's internal API are required. The API format and authentication requirements may change, and the service may reject requests.
