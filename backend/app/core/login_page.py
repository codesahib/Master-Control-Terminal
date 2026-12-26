from fastapi.responses import HTMLResponse


def login_page(error: bool = False) -> HTMLResponse:
    message = '<p class="error" role="alert">Invalid email or password.</p>' if error else ""
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Master Terminal · Sign in</title>
<style>
* {{ box-sizing: border-box }} body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px; color: #e4e7ed; background: #11151c; font: 15px system-ui, sans-serif }}
main {{ width: min(100%, 400px); padding: 32px; background: #181e28; border: 1px solid #303a49; border-radius: 16px }}
h1 {{ font-size: 24px; margin: 0 0 28px }} label {{ display: block; font-weight: 600; margin: 16px 0 6px }}
input, button {{ width: 100%; font: inherit; padding: 12px; border-radius: 8px }} input {{ border: 1px solid #465264; background: #11151c; color: inherit }}
button {{ margin-top: 24px; background: #86c8ff; border: 0; color: #11151c; font-weight: 650; cursor: pointer }}
input:focus-visible, button:focus-visible {{ outline: 2px solid #86c8ff; outline-offset: 2px }} .error {{ color: #ffb3b3 }}
</style></head><body><main><h1>Master Terminal</h1>{message}
<form action="/login" method="post"><label for="email">Email</label><input type="email" id="email" name="email" autocomplete="username" required>
<label for="password">Password</label><input type="password" id="password" name="password" autocomplete="current-password" required>
<button type="submit">Sign in</button></form></main></body></html>""", status_code=401 if error else 200,
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"})
