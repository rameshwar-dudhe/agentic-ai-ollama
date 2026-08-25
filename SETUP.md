# Setup

Every step below was run on a fresh Linux machine with no GPU, 5.3 GB RAM, and
nothing preinstalled. The troubleshooting section covers the problems that
actually came up, not hypothetical ones.

Total download: **~3.3 GB** (1.36 GB runtime + 1.9 GB model). Budget 20-30
minutes on a normal connection.

---

## 1. Install the Ollama runtime

Ollama is two pieces: a small launcher binary, and a ~1.36 GB runtime that
contains `llama-server` — the thing that actually runs the model. **You need
both.** Installing only the launcher is the single most common way to end up
stuck (see troubleshooting).

The official one-liner installs both:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

**On a machine with no NVIDIA GPU, prefer this instead.** The official script
also downloads ~1 GB of CUDA libraries that will never be used:

```bash
curl -fL https://ollama.com/download/ollama-linux-amd64.tar.zst -o ollama.tar.zst
sudo tar --zstd -xf ollama.tar.zst -C /usr/local
rm ollama.tar.zst
```

Verify — **this is the check that matters**:

```bash
ls -la /usr/local/lib/ollama/llama-server
```

If that file is missing, the runtime did not install. Nothing else will work.

## 2. Start the server

```bash
ollama serve
```

Leave it running in its own terminal. On a normal desktop the installer sets up
a systemd service and this is already running; in a container it usually isn't,
so start it by hand:

```bash
nohup ollama serve > /tmp/ollama.log 2>&1 &
```

Verify:

```bash
curl -s http://localhost:11434/api/tags
```

A JSON response (even `{"models":[]}`) means it is up.

## 3. Pull a model

```bash
ollama pull qwen2.5:3b      # 1.9 GB
```

**Pull one thing at a time.** Two large downloads running at once will crawl to
a near-stop competing for bandwidth.

Verify:

```bash
ollama list
```

| Model | Size | Verdict |
| --- | --- | --- |
| `qwen2.5:0.5b` | 397 MB | Works, but invents tool arguments. Fine for a fast smoke test. |
| `qwen2.5:3b` | 1.9 GB | **Recommended.** Chains tools correctly; still makes reasoning mistakes. |
| `qwen2.5:7b` | 4.7 GB | Better, if you have the RAM. Needs ~5 GB free. |

## 4. Install the Python side

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The only dependency is `ollama`. Everything else is standard library.

## 5. Run it

```bash
.venv/bin/python agent.py
```

```
Local agent on qwen2.5:3b. Tools: calculator, list_files, read_file, write_file
Type a message, or Ctrl-D to quit.

you> what is 137 * 24?
  [calling calculator(expression='137 * 24')]

model> 137 * 24 equals 3288.
```

Ctrl-D quits.

## 6. Run the tests

```bash
.venv/bin/python -m unittest -v test_agent
```

16 tests, about 19 seconds. See [TESTING.md](TESTING.md) for what they cover.

---

## Troubleshooting

### `llama-server binary not found`

```
Error: error starting llama-server: llama-server binary not found
(checked: /usr/local/lib/ollama/llama-server, ...)
```

The launcher installed but the runtime didn't. This happens if the install
script was interrupted — `ollama --version` still works and `ollama pull` still
downloads models, so everything *looks* fine until you try to actually run one.

Fix: install the runtime (step 1), then **restart `ollama serve`** so it picks
up the new libraries.

### Downloads crawl at a few KB/s

Two large downloads at once will starve each other. Run them one at a time.

To check whether it is really your connection, test against something else:

```bash
curl -sL -m 15 -o /dev/null -w "%{speed_download} B/s\n" https://pypi.org/simple/
```

When measuring a download speed with `curl`, **always pass `-L`**. Ollama's
download URL is a 307 redirect to a CDN; without `-L` curl stops at the
redirect and reports 0 B/s, which looks exactly like a dead connection.

### `Failed to start ollama.service: Unit ollama.service not found`

No systemd in this environment (common in containers). Start the server
manually — see step 2.

### `Can't reach Ollama at localhost:11434`

The server isn't running. Start it, and check nothing else holds the port:

```bash
curl -s http://localhost:11434/api/tags || echo "not running"
```

### The model is slow

Expected on CPU. First reply after startup is slowest — the model has to be
loaded into RAM. It stays loaded for about 5 minutes between requests.

With 5.3 GB total RAM, `qwen2.5:3b` fits but leaves little headroom. Close
other heavy applications if it swaps.

### The model gives a wrong answer

That is the model, not the plumbing. Run the tests — if they pass, the agent
loop is doing its job and the model simply reasoned badly. See the honest-notes
section of the [README](README.md#honest-notes-on-small-models).

---

## Uninstalling

```bash
ollama rm qwen2.5:3b                 # free 1.9 GB
sudo rm -rf /usr/local/lib/ollama /usr/local/bin/ollama
rm -rf ~/.ollama                     # all downloaded models
rm -rf .venv
```
