import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import urlopen

from playwright.sync_api import Error as PlaywrightError, sync_playwright
from prompt_toolkit.application import Application, get_app
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, VSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.widgets import TextArea

BASE_URL = "https://chatgpt.com"
PAGE_SIZE = 100
DEFAULT_PORT = 9222


def find_chatgpt_tab(cdp_url):
    try:
        with urlopen(f"{cdp_url}/json/list", timeout=5) as response:
            tabs = json.load(response)
    except (OSError, URLError, ValueError) as error:
        raise RuntimeError(
            f"Could not connect to the browser at {cdp_url}. "
            f"Make sure the browser was started with --remote-debugging-port={urlparse(cdp_url).port}."
        ) from error
    return any(tab.get("type") == "page" and urlparse(tab.get("url", "")).hostname == "chatgpt.com"
               for tab in tabs)


class BrowserSession:
    def __init__(self, cdp_url):
        self.cdp_url = cdp_url
        self.executor = ThreadPoolExecutor(max_workers=1)

    def start(self):
        self.playwright = sync_playwright().start()
        try:
            try:
                self.browser = self.playwright.chromium.connect_over_cdp(self.cdp_url, timeout=10000)
            except PlaywrightError as error:
                raise RuntimeError(
                    f"Could not connect to the browser at {self.cdp_url}. "
                    f"Make sure the browser was started with --remote-debugging-port={urlparse(self.cdp_url).port}."
                ) from error
            if not self.browser.contexts:
                raise RuntimeError("No profile was found in the connected browser.")
            context = self.browser.contexts[0]
            self.page = next((page for page in context.pages
                              if urlparse(page.url).hostname == "chatgpt.com"), None)
            if self.page is None:
                raise RuntimeError("The ChatGPT tab is no longer available. Open it in Vivaldi and try again.")
        except BaseException:
            self.playwright.stop()
            raise

    def close(self):
        # Disconnect Playwright without closing the user's browser or tabs.
        self.playwright.stop()

    def token(self):
        return self.page.evaluate("""async () => {
            const response = await fetch('/api/auth/session');
            const data = await response.json();
            return data.accessToken || null;
        }""")

    def request(self, path, method="GET", body=None):
        result = self.page.evaluate("""async ({path, method, body}) => {
            const auth = await fetch('/api/auth/session', {credentials: 'include'}).then(r => r.json());
            if (!auth.accessToken) return {error: 'Session expired; please sign in again in the browser.'};
            const response = await fetch(path, {method, credentials: 'include',
                headers: {'Authorization': `Bearer ${auth.accessToken}`, 'Content-Type': 'application/json'},
                body: body == null ? undefined : JSON.stringify(body)});
            if (!response.ok) return {error: `HTTP ${response.status}`};
            return {data: await response.json()};
        }""", {"path": path, "method": method, "body": body})
        if result.get("error"):
            raise RuntimeError(result["error"])
        return result["data"]


def api(session, path, method="GET", body=None):
    return session.executor.submit(session.request, path, method, body).result()


def get_chats(session):
    chats = {}
    for archived in (False, True):
        offset = 0
        while True:
            path = (f"/backend-api/conversations?offset={offset}&limit={PAGE_SIZE}"
                    f"&order=updated&is_archived={str(archived).lower()}")
            data = api(session, path)
            items = data.get("items", [])
            if not items:
                break
            for chat in items:
                chats[chat["id"]] = chat
            offset += len(items)
            print(f"\rChats loaded: {len(chats)}", end="", flush=True)
            if data.get("total") is not None and offset >= data["total"]:
                break
            time.sleep(0.3)
    print()
    return sorted(chats.values(), key=lambda chat: chat.get("update_time") or "", reverse=True)


def chat_label(chat):
    title = " ".join((chat.get("title") or "Untitled").split())
    try:
        date = datetime.fromisoformat((chat.get("update_time") or "").replace("Z", "+00:00")).strftime("%Y-%m-%d")
    except ValueError:
        date = "----------"
    return f"{date} | {'[Archived] ' if chat.get('is_archived') else ''}{title}"


def format_preview(data):
    mapping = data.get("mapping") or {}
    # Follow the active branch so regenerated responses are not duplicated.
    chain, seen = [], set()
    node_id = data.get("current_node")
    while node_id and node_id in mapping and node_id not in seen:
        seen.add(node_id)
        node = mapping[node_id]
        chain.append(node)
        node_id = node.get("parent")
    nodes = reversed(chain) if chain else mapping.values()
    messages = []
    for node in nodes:
        message = node.get("message") or {}
        role = (message.get("author") or {}).get("role")
        if role not in ("user", "assistant"):
            continue
        content = message.get("content") or {}
        parts = content.get("parts") or []
        text = "\n".join(part for part in parts if isinstance(part, str)).strip()
        if text:
            messages.append(f"{'You' if role == 'user' else 'ChatGPT'}:\n{text}")
    return "\n\n".join(messages) or "This chat has no text messages to preview."


def select_chats(chats, session):
    selected, cache = set(), {}
    state = {"index": 0, "visible": chats, "requested": None}
    search = TextArea(height=1, prompt="Search: ", multiline=False)
    preview = TextArea(text="", read_only=True, scrollbar=True, wrap_lines=True)
    bindings = KeyBindings()

    def load_preview():
        visible = state["visible"]
        if not visible:
            state["requested"] = None
            preview.text = "No chats found."
            return
        chat = visible[state["index"]]
        chat_id = chat["id"]
        state["requested"] = chat_id
        if chat_id in cache:
            preview.text = cache[chat_id]
            return
        preview.text = "Loading preview..."
        future = session.executor.submit(session.request, f"/backend-api/conversation/{chat_id}")

        def complete(result):
            try:
                text = format_preview(result.result())
            except Exception as error:
                text = f"Could not load preview: {error}"
            def show():
                cache[chat_id] = text
                if state["requested"] == chat_id:
                    preview.text = text
                    app.invalidate()
            try:
                app.loop.call_soon_threadsafe(show)
            except RuntimeError:
                pass
        future.add_done_callback(complete)

    def filter_chats(_):
        query = search.text.casefold().split()
        state["visible"] = [c for c in chats if all(word in chat_label(c).casefold() for word in query)]
        state["index"] = 0
        load_preview()

    search.buffer.on_text_changed += filter_chats

    def list_text():
        lines = []
        for index, chat in enumerate(state["visible"]):
            marker = "●" if chat["id"] in selected else "○"
            style = "reverse" if index == state["index"] else ""
            if index == state["index"]:
                lines.append(("[SetCursorPosition]", ""))
            lines.append((style, f" {marker} {chat_label(chat)} "))
            lines.append(("", "\n"))
        return lines or [("", "  No matches")]

    listing = Window(FormattedTextControl(list_text, focusable=False),
                     width=lambda: max(1, (get_app().output.get_size().columns - 1) // 2),
                     wrap_lines=False, always_hide_cursor=True)
    @bindings.add("up")
    @bindings.add("down")
    def move(event):
        if state["visible"]:
            delta = -1 if event.key_sequence[0].key == "up" else 1
            state["index"] = (state["index"] + delta) % len(state["visible"])
            load_preview()

    @bindings.add("c-space")
    def toggle(event):
        if state["visible"]:
            chat_id = state["visible"][state["index"]]["id"]
            if chat_id in selected:
                selected.remove(chat_id)
            else:
                selected.add(chat_id)

    @bindings.add("enter")
    @bindings.add("c-d")
    def accept(event):
        event.app.exit(result=[c["id"] for c in chats if c["id"] in selected])

    @bindings.add("c-c")
    @bindings.add("escape")
    def cancel(event):
        event.app.exit(result=[])

    @bindings.add("pageup")
    @bindings.add("pagedown")
    def scroll(event):
        amount = max(1, (preview.window.render_info.window_height if preview.window.render_info else 10) - 1)
        document = preview.buffer.document
        if event.key_sequence[0].key == "pageup":
            offset = document.get_cursor_up_position(count=amount)
            if not offset:
                width = preview.window.render_info.window_width if preview.window.render_info else 40
                offset = -min(document.cursor_position_col, amount * max(1, width - 1))
        else:
            offset = document.get_cursor_down_position(count=amount)
            if not offset:
                width = preview.window.render_info.window_width if preview.window.render_info else 40
                offset = min(len(document.current_line_after_cursor), amount * max(1, width - 1))
        preview.buffer.cursor_position += offset
        preview.window.vertical_scroll = preview.buffer.document.cursor_position_row


    root = HSplit([search, VSplit([listing, Window(width=1, char="│"), preview]),
                   Window(FormattedTextControl("↑/↓ navigate  Ctrl+Space select  PgUp/PgDn scroll  Ctrl+D/Enter review deletion  Esc cancel"), height=1)])
    app = Application(layout=Layout(root, focused_element=search), key_bindings=bindings, full_screen=True)
    # The event loop is available only after the application starts.
    app.pre_run_callables.append(load_preview)
    return app.run()


def main(port=DEFAULT_PORT):
    cdp_url = f"http://localhost:{port}"
    if not find_chatgpt_tab(cdp_url):
        print("Open https://chatgpt.com in Vivaldi and sign in before continuing.")
        input("Press Enter when the ChatGPT tab is open... ")
        if not find_chatgpt_tab(cdp_url):
            print("ChatGPT tab not found. Open it in the Vivaldi profile with remote debugging enabled.")
            return
    session = BrowserSession(cdp_url)
    started = False
    try:
        session.executor.submit(session.start).result()
        started = True
        if not session.executor.submit(session.token).result():
            print("Sign in to ChatGPT in the Vivaldi tab.")
            input("Press Enter after signing in... ")
            if not session.executor.submit(session.token).result():
                print("Could not sign in.")
                return
        print("Loading chats...")
        chats = get_chats(session)
        if not chats:
            print("No chats found.")
            return
        selected = select_chats(chats, session)
        if not selected:
            print("No chats selected.")
            return
        chat_map = {chat["id"]: chat for chat in chats}
        print(f"\nChats selected: {len(selected)}\n")
        for chat_id in selected:
            print(f"  - {chat_label(chat_map[chat_id])}")
        if input("Delete the selected chats? [y/N]: ").strip().lower() != "y":
            print("Deletion cancelled.")
            return
        deleted = failed = 0
        for index, chat_id in enumerate(selected, 1):
            try:
                api(session, f"/backend-api/conversation/{chat_id}", "PATCH", {"is_visible": False})
                deleted += 1
                print(f"[{index}/{len(selected)}] ✓ {chat_map[chat_id].get('title')}")
            except Exception as error:
                failed += 1
                print(f"[{index}/{len(selected)}] ✗ {chat_map[chat_id].get('title')}: {error}")
            time.sleep(0.5)
        print(f"\nDeleted: {deleted}\nFailed: {failed}")

    finally:
        if started:
            session.executor.submit(session.close).result()
        session.executor.shutdown(wait=True)


def port_number(value):
    try:
        port = int(value)
        if 1 <= port <= 65535:
            return port
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("port must be an integer between 1 and 65535")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Browse and delete ChatGPT conversations.")
    parser.add_argument("--port", type=port_number, default=DEFAULT_PORT,
                        help="browser remote debugging port (default: %(default)s)")
    args = parser.parse_args()
    try:
        main(args.port)
    except KeyboardInterrupt:
        print("\nOperation interrupted.")
    except (RuntimeError, OSError, PlaywrightError) as error:
        print(f"Error: {error}")
