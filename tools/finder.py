"""Find Sketchfab models (CC0 / CC BY only), ask for approval in a GitHub issue, download ticked ones."""
import json, os, re, sys, urllib.parse, urllib.request

API = "https://api.sketchfab.com/v3"
TITLE = "Model approval"
CHOICES = 3
MAX_BYTES = 90 * 1024 * 1024  # GitHub refuses files over 100 MB

def call(url, token=None, data=None):
    headers = {"User-Agent": "model-finder", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = token
    body = json.dumps(data).encode() if data else None
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=60) as r:
        return json.load(r)

def github(path, data=None):
    repo = os.environ["GITHUB_REPOSITORY"]
    return call(f"https://api.github.com/repos/{repo}/{path}", "Bearer " + os.environ["GITHUB_TOKEN"], data)

def wanted():
    for line in open("assets/list.txt", encoding="utf-8"):
        parts = [p.strip() for p in line.split("|")]
        if line.startswith("#") or len(parts) < 2:
            continue
        name = re.sub(r"[^a-z0-9_]+", "_", parts[0].lower())
        yield name, parts[1], "animated" in parts[2:]

def have(name):
    return any(os.path.exists(f"assets/models/{name}.{ext}") for ext in ("glb", "zip"))

def allowed(label):
    label = label.lower()
    if any(bad in label for bad in ("noncommercial", "noderiv", "sharealike")):
        return False
    return "cc0" in label or "public domain" in label or "attribution" in label

def search(words, animated, seen):
    found = []
    for lic in ("cc0", "by"):
        query = {"type": "models", "q": words, "downloadable": "true", "license": lic, "count": 24}
        if animated:
            query["animated"] = "true"
        for hit in call(f"{API}/search?" + urllib.parse.urlencode(query)).get("results", []):
            if len(found) >= CHOICES:
                return found
            uid = hit["uid"]
            if uid in seen:
                continue
            seen.append(uid)
            model = call(f"{API}/models/{uid}")
            label = (model.get("license") or {}).get("label", "")
            size = ((model.get("archives") or {}).get("glb") or {}).get("size") or 0
            if not allowed(label) or size > MAX_BYTES or (animated and not model.get("animationCount")):
                continue
            found.append(model)
    return found

def find():
    path = "assets/seen.json"
    seen = json.load(open(path)) if os.path.exists(path) else {}
    body = ["Tick **one** box for each thing you like. Then run **Model finder** with mode **download**.",
            "Don't like any? Leave them unticked and run mode **find** again.", ""]
    total = 0
    for name, words, animated in wanted():
        if have(name):
            continue
        body.append(f"## {name}")
        models = search(words, animated, seen.setdefault(name, []))
        if not models:
            body.append(f"Nothing new found for “{words}”. Try other words in `assets/list.txt`.")
        for m in models:
            total += 1
            images = sorted(m["thumbnails"]["images"], key=lambda i: abs(i["width"] - 640))
            title = re.sub(r"[\[\]<>@#|`]", "", m["name"])
            size = ((m.get("archives") or {}).get("glb") or {}).get("size") or 0
            body += [f"- [ ] [{title}]({m['viewerUrl']}) <!-- {name} {m['uid']} -->",
                     f"  {m['license']['label']}, animations: {m.get('animationCount', 0)}, "
                     f"faces: {m.get('faceCount', 0):,}, size: {size / 1e6:.1f} MB",
                     "", f"  <img src=\"{images[0]['url']}\" width=\"420\">", ""]
    if total or len(body) > 3:
        issue = github("issues", {"title": TITLE, "body": "\n".join(body)})
        print("Choose your models here:", issue["html_url"])
    else:
        print("Everything in the list is already downloaded.")
    os.makedirs("assets", exist_ok=True)
    json.dump(seen, open(path, "w"), indent=1)

def ticked():
    for issue in github("issues?state=open&per_page=100"):
        # only issues this workflow made, so strangers can't add downloads
        if issue["title"] == TITLE and issue["user"]["login"] == "github-actions[bot]":
            yield from re.findall(r"- \[[xX]\] .*<!-- (\w+) (\w+) -->", issue["body"])

def download():
    token = os.environ.get("SKETCHFAB_TOKEN")
    if not token:
        sys.exit("Add the SKETCHFAB_TOKEN secret first (Settings, Secrets and variables, Actions).")
    os.makedirs("assets/models", exist_ok=True)
    for name, uid in ticked():
        if have(name):
            continue
        model = call(f"{API}/models/{uid}")
        links = call(f"{API}/models/{uid}/download", "Token " + token)
        ext, info = ("glb", links["glb"]) if "glb" in links else ("zip", links["gltf"])
        if info.get("size", 0) > MAX_BYTES:
            print(f"Skipped {name}: too big for GitHub.")
            continue
        urllib.request.urlretrieve(info["url"], f"assets/models/{name}.{ext}")
        with open("credits.txt", "a", encoding="utf-8") as f:
            f.write(f"\n{name}.{ext} | \"{model['name']}\" by {model['user']['username']} | "
                    f"{model['viewerUrl']} | {model['license']['label']}\n")
        print("Downloaded", name)

if __name__ == "__main__":
    {"find": find, "download": download}[sys.argv[1]]()
