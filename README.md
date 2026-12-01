# ChatGPT History Cleaner

## Installation and usage

```bash
pip install -r requirements.txt
python script.py
```

Start Vivaldi with `--remote-debugging-port=9222` and sign in to ChatGPT in that browser. The program connects to `http://localhost:9222` through Playwright, using the existing browser profile. If no ChatGPT tab is open, it opens one and prompts you to sign in. The browser and its tabs remain open after the program exits.

The debugging port provides access to the browser and its session. Do not expose it to other devices or untrusted applications.

The chat list appears on the left and a preview of the selected chat's active branch appears on the right. Type to search, use the arrow keys to navigate, and press Ctrl+Space to select chats. Use Page Up/Page Down to scroll the preview, Enter to continue, and Esc to cancel. You must type `DELETE` to confirm deletion.

An interactive terminal and access to ChatGPT's internal API are required. The API format and authentication requirements may change, and the service may reject requests.
