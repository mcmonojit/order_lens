# Code Review — S3 Upload Script

Files reviewed:
- `src/utils/s3/upload_to_s3.py`
- `src/utils/s3/s3_client.py`
- `src/utils/progress_bar/progress_compute.py`
- `resources/config.py`

---

## Double Logging — Expected or Unexpected?

**Unexpected. This is a bug — here is the cause.**

`load_dotenv()` is called in **two places**:

| File | Line |
|---|---|
| `resources/config.py` | Line 4 — called at module level when the file is imported |
| `src/utils/s3/s3_client.py` | Line 7 — called again inside `S3ClientManager.__init__` |

When `upload_to_s3.py` runs, Python imports `config` first (line 4 of the script), which triggers `load_dotenv()`. Then when `S3ClientManager()` is instantiated (line 12), `load_dotenv()` runs a second time.

This double call does not cause duplicate uploads — `upload_file` is only called once per file — but it **can** cause `tqdm` to print the progress bar description line twice depending on the terminal and tqdm version, which is likely what produced the double filename output you saw.

There is also a subtler risk: if environment variables were partially set before the script ran, the second `load_dotenv()` call may silently override values depending on the `override` flag (default is `False`, meaning it won't override already-set env vars — but this is not obvious from reading the code).

### How to fix it

**Option 1 — Remove `load_dotenv()` from `s3_client.py` (recommended).**

`config.py` is already the single place that owns configuration loading. `S3ClientManager` should trust that the environment is already set up by the time it is instantiated. Remove lines 1 and 7 from `s3_client.py`:

```python
# s3_client.py — after fix
import os
import boto3

class S3ClientManager:
    def __init__(self):
        self.s3_client = boto3.client(
            's3',
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY"),
            aws_secret_access_key=os.getenv("AWS_SECRET_KEY"),
            region_name=os.getenv("AWS_S3_BUCKET_REGION")
        )

    def get_client(self):
        return self.s3_client
```

**Option 2 — Remove `load_dotenv()` from `config.py` and keep it only at the entry point.**

Call `load_dotenv()` once at the top of `upload_to_s3.py` before any imports that need env vars. This is the strictest approach — the entry point owns environment setup, and all other modules just read `os.getenv`. However it means every entry point script must remember to call it, which is error-prone.

Option 1 is cleaner for this project structure.

---

## Code Review Findings

### `upload_to_s3.py`

**1. No `if __name__ == "__main__":` guard** *(Minor)*

All logic runs at module level. If this file is ever imported by a test or orchestrator, the upload loop executes immediately. Wrap the upload logic in a function and protect it:

```python
def run():
    for csv_file in DATA_DIR.glob("*.csv"):
        ...

if __name__ == "__main__":
    run()
```

**2. Leftover commented-out code** *(Minor)*

Line 9 (`# DATA_DIR = Path(r"E:\PyCharm...")`) and line 20 (`# file_size = os.path.getsize(...)`) are dead code. The hardcoded path on line 9 also contains a machine-specific absolute path — if this ever gets uncommented by mistake it breaks on any other machine. Remove both lines.

**3. Typo in final print statement** *(Minor)*

```python
print(f"All files upload")   # line 39 — should be "uploaded"
```

This is also not an f-string in practice (no `{}` placeholders), so the `f` prefix is unnecessary.

**4. The `try/finally` only covers the upload, not the callback creation** *(Minor)*

If `UploadProgressCallback(str(csv_file))` raises (e.g., file not readable), `progress_bar_callback` is never assigned and `finally` would raise a `NameError`. Move the callback creation inside the `try`:

```python
try:
    progress_bar_callback = UploadProgressCallback(str(csv_file))
    s3_client.upload_file(...)
finally:
    progress_bar_callback.close()
```

---

### `s3_client.py`

**5. `load_dotenv()` called here as well as in `config.py`** *(Bug — root cause of double logging, described above)*

**6. No validation that credentials were actually loaded** *(Minor)*

If the `.env` file is missing or a key is misspelled, `os.getenv(...)` returns `None` silently and boto3 will raise a confusing `NoCredentialsError` at upload time — far from where the problem actually is. A minimal guard makes the failure obvious early:

```python
def __init__(self):
    access_key = os.getenv("AWS_ACCESS_KEY")
    secret_key = os.getenv("AWS_SECRET_KEY")
    region = os.getenv("AWS_S3_BUCKET_REGION")

    if not all([access_key, secret_key, region]):
        raise EnvironmentError(
            "Missing one or more required AWS env vars: "
            "AWS_ACCESS_KEY, AWS_SECRET_KEY, AWS_S3_BUCKET_REGION"
        )

    self.s3_client = boto3.client(
        's3',
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region
    )
```

---

### `progress_compute.py`

**7. No issues.** The class is clean — single responsibility, correct use of `__call__`, fresh instance expected per file, and `close()` exposed for the caller to manage cleanup. Nothing to change here.

---

### `config.py`

**8. Hardcoded bucket name and base path** *(Minor)*

`S3_BUCKET_NAME` and `S3_BASE_PATH` are hardcoded strings on lines 6–7. If you ever need a staging vs production bucket, you'd have to change the source file. Move them to the `.env` file alongside the other config values and read them with `os.getenv(...)` like `local_data_directory` already does.

---

## Summary

| # | File | Finding | Severity |
|---|---|---|---|
| 1 | `s3_client.py` | Duplicate `load_dotenv()` — root cause of double log output | Bug |
| 2 | `upload_to_s3.py` | No `if __name__ == "__main__":` guard | Minor |
| 3 | `upload_to_s3.py` | Leftover commented-out dead code (hardcoded path + unused variable) | Minor |
| 4 | `upload_to_s3.py` | Typo in final print + unnecessary `f` prefix | Minor |
| 5 | `upload_to_s3.py` | Callback instantiation outside `try` block | Minor |
| 6 | `s3_client.py` | No validation that env vars loaded successfully | Minor |
| 7 | `progress_compute.py` | No issues | — |
| 8 | `config.py` | Bucket name and base path hardcoded instead of read from env | Minor |
