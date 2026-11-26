# S3 Upload Script — Guidance Notes

---

## 1. How to Implement a Progress Bar for CSV Uploads

The core idea: `boto3`'s `upload_file` accepts a **callback** parameter. The callback is a function that boto3 calls repeatedly as bytes are transferred, passing the number of bytes transferred in that chunk. You accumulate these chunk sizes to track overall progress.

### Steps to implement

**Step 1 — Get the file size before uploading.**
Use `os.path.getsize(filepath)` or `Path(filepath).stat().st_size` to get the total bytes of the file. You need this upfront so you can calculate percentage completion.

**Step 2 — Install `tqdm`.**
`tqdm` is a lightweight progress bar library. Install it with:
```
pip install tqdm
```

**Step 3 — Create a callback class.**
Write a small class that:
- Accepts the total file size in its `__init__`
- Wraps a `tqdm` progress bar instance
- Has a `__call__` method (makes the object callable) that receives `bytes_transferred` per chunk and calls `tqdm`'s `.update()` with that value

The reason a class works better than a plain function here is **state** — you need to remember the running total and hold a reference to the progress bar object across multiple callback invocations.

**Step 4 — Pass the callback to `upload_file`.**
`boto3`'s `upload_file` has a `Callback` keyword argument. Instantiate your callback class with the file's size and pass it there.

**Step 5 — Close the progress bar after each upload.**
Call `.close()` on the `tqdm` instance inside the callback class (or in a `finally` block) so the terminal display is cleaned up between files.

### Where this fits in your current code

In `upload_to_s3.py`, your loop is:
```python
for csv_file in DATA_DIR.glob("*.csv"):
    ...
    s3_client.upload_file(Filename=..., Bucket=..., Key=..., Callback=???)
```
You would replace `Callback=???` with an instance of your callback class, created fresh for each file.

### Key things to be careful about
- Create a **new** callback instance per file — otherwise the progress bar accumulates bytes across files.
- `tqdm`'s `unit` and `unit_scale` parameters make byte counts human-readable (e.g., `unit='B', unit_scale=True`).
- boto3 does **not** guarantee chunk size — your callback must handle variable-sized chunks.

### The callback class

```python
import os
from tqdm import tqdm

class UploadProgressCallback:
    def __init__(self, filepath):
        self._filename = os.path.basename(filepath)
        self._total_size = os.path.getsize(filepath)
        self._progress_bar = tqdm(
            total=self._total_size,
            unit='B',
            unit_scale=True,        # shows KB, MB instead of raw bytes
            desc=self._filename     # label shown left of the bar
        )

    def __call__(self, bytes_transferred):
        self._progress_bar.update(bytes_transferred)

    def close(self):
        self._progress_bar.close()
```

**How it plugs into your existing loop in `upload_to_s3.py`:**

```python
for csv_file in DATA_DIR.glob("*.csv"):
    folder_name = csv_file.stem
    file_name = csv_file.name
    s3_key = f"{s3_base_path}/{folder_name}/{file_name}"

    callback = UploadProgressCallback(str(csv_file))   # fresh instance per file

    try:
        s3_client.upload_file(
            Filename=str(csv_file),
            Bucket=bucket_name,
            Key=s3_key,
            Callback=callback                          # boto3 calls callback.__call__() per chunk
        )
    finally:
        callback.close()                               # always clean up the bar, even on error
```

**Why `__call__` makes the object callable:**

Normally you call a function like `my_func(42)`. When a class defines `__call__`, an *instance* of it can be called the same way — `my_obj(42)` — which internally runs `my_obj.__call__(42)`. Boto3 expects a plain callable (something it can do `callback(bytes)` on), so a class with `__call__` satisfies that contract while also letting you store state (`_total_size`, the `tqdm` instance) between calls. A plain function can't hold state across calls the same way.

---

## 2. What is `if __name__ == "__main__":` and Why Does It Matter?

### The problem this guard solves

When Python imports a module (e.g., `import upload_to_s3`), it **executes every line at the module's top level immediately**. That means your current script would start uploading files the moment another file imports it — even if the importer just wanted to reuse a helper function.

The `if __name__ == "__main__":` guard prevents this.

### How Python's `__name__` works

Every Python file has a built-in variable called `__name__`.

| Scenario | Value of `__name__` |
|---|---|
| You run the file directly (`python upload_to_s3.py`) | `"__main__"` |
| Another file imports it (`import upload_to_s3`) | `"upload_to_s3"` (the module name) |

So the guard says: *"only run this block if this file was executed directly, not imported."*

### Concrete example

**Without the guard (your current code):**
```python
# upload_to_s3.py
s3_client = s3_client_provider.get_client()   # runs on import too

for csv_file in DATA_DIR.glob("*.csv"):        # runs on import too
    s3_client.upload_file(...)
```

```python
# some_other_file.py
import upload_to_s3   # <-- this IMMEDIATELY starts uploading files!
```

**With the guard:**
```python
# upload_to_s3.py
def run_upload():
    s3_client = s3_client_provider.get_client()
    for csv_file in DATA_DIR.glob("*.csv"):
        s3_client.upload_file(...)

if __name__ == "__main__":
    run_upload()     # only runs when executed directly
```

```python
# some_other_file.py
import upload_to_s3           # safe — nothing executes
upload_to_s3.run_upload()     # you control when it runs
```

### Why this matters for your script specifically

Right now `upload_to_s3.py` creates an S3 client and starts uploading at module level (lines 10–28). If you ever:
- Write a test that imports this file
- Build a scheduler or orchestrator that imports it
- Add a `main.py` that imports utility modules

...the upload would trigger unexpectedly. Wrapping the upload logic in a function and protecting execution with the guard makes the script safe to import.

---

## 3. IAM Role-Based Authentication vs. Access Keys

### Why access keys are discouraged

| Risk | Detail |
|---|---|
| Secret leakage | Keys in `.env` files get accidentally committed to git |
| No expiry | Long-lived keys remain valid until manually rotated |
| Broad scope | One leaked key exposes everything it has permission for |
| Manual rotation | You must remember to rotate them; there's no automatic expiry |

### How IAM role-based auth works

An IAM role is an AWS identity with permissions attached to it. Instead of "here are credentials", you say "this machine/process IS this role". AWS automatically issues and rotates short-lived temporary credentials in the background — your code never sees a key.

### Is it possible here?

**Yes, but it depends on where your script runs.**

#### Option A — Running on an AWS service (EC2, Lambda, ECS, etc.)
This is the ideal case. You attach an IAM role directly to the compute resource (e.g., an EC2 instance profile). Then in `s3_client.py` you simply remove the credentials entirely:

```python
self.s3_client = boto3.client('s3', region_name=os.getenv("AWS_S3_BUCKET_REGION"))
```

`boto3` follows the **credential chain** — it automatically picks up the role's temporary credentials from the instance metadata service. No keys, no `.env`, nothing to leak.

#### Option B — Running locally (your current setup on Windows/PyCharm)
Your local machine is not an AWS resource, so it has no attached role. You have two practical options:

1. **AWS SSO / IAM Identity Center** — configure a named profile via `aws configure sso`. Your code uses a profile name instead of raw keys. Credentials are short-lived and refreshed automatically via the AWS CLI.

2. **`aws sts assume-role`** — your local credentials (or SSO session) call STS to assume a specific role and receive temporary credentials scoped to that role's permissions. These expire (typically in 1 hour) and must be refreshed.

---

### AWS SSO Setup — Step by Step

#### What is AWS SSO (IAM Identity Center)?

AWS SSO is a service that lets you log in to AWS once via a browser (like logging into Google), and in return AWS gives your local machine **short-lived temporary credentials** that expire automatically. You never store a long-lived access key anywhere.

The flow looks like this:

```
Your terminal  -->  browser login (AWS SSO portal)  -->  AWS issues temp credentials
                                                          (valid for a few hours)
```

---

#### Prerequisites

- AWS CLI v2 installed (`aws --version` should show `aws-cli/2.x.x`)
- Your AWS account must have **IAM Identity Center** enabled (ask your AWS admin if unsure)
- You need to know your **SSO start URL** — it looks like `https://your-org.awsapps.com/start`

---

#### Step 1 — Run the SSO configure command

Open your terminal and run:

```bash
aws configure sso
```

The CLI will ask you a series of questions interactively:

```
SSO session name (Recommended): my-dev-session
SSO start URL [None]: https://your-org.awsapps.com/start
SSO region [None]: ap-south-1          # the region where your SSO is configured
SSO registration scopes [sso:account:access]:   # just press Enter to accept default
```

---

#### Step 2 — Browser login

After Step 1, the CLI opens your browser automatically and asks you to log in to your AWS SSO portal (similar to a Google/Microsoft login page). Once you approve, the browser shows a confirmation and you return to the terminal.

---

#### Step 3 — Select account and role

Back in the terminal, the CLI lists the AWS accounts and roles you have access to:

```
There are 2 AWS accounts available to you.
> my-company-dev  (123456789012)
  my-company-prod (987654321098)

Using the account ID 123456789012
There are 2 roles available to you.
> S3UploadRole
  ReadOnlyAccess
```

Pick the account and role appropriate for your upload script.

---

#### Step 4 — Set a profile name

The CLI then asks:

```
CLI profile name [S3UploadRole-123456789012]: order-lens-dev
```

Give it a memorable name — you'll use this in your code. Here `order-lens-dev` is used as the example.

This writes an entry to `~/.aws/config` that looks like:

```ini
[profile order-lens-dev]
sso_session = my-dev-session
sso_account_id = 123456789012
sso_role_name = S3UploadRole
region = ap-south-1
output = json
```

---

#### Step 5 — Use the profile in your code

Update `s3_client.py` to use the profile instead of raw keys:

```python
import boto3

class S3ClientManager:
    def __init__(self):
        session = boto3.Session(profile_name="order-lens-dev")
        self.s3_client = session.client('s3')

    def get_client(self):
        return self.s3_client
```

No `.env` file, no `os.getenv("AWS_ACCESS_KEY")` — the credentials come from the SSO session automatically.

---

#### Step 6 — Logging in before running your script

SSO credentials expire (typically after 8 hours). Before running your script each day, refresh them with:

```bash
aws sso login --profile order-lens-dev
```

This opens the browser again for a quick re-authentication. After that your script runs normally until the session expires again.

---

#### Summary of what changes

| Before (access keys) | After (SSO) |
|---|---|
| Keys stored in `.env` | No keys stored anywhere |
| Keys never expire | Credentials expire automatically (8h typical) |
| Risk of accidental git commit | Nothing sensitive to commit |
| `boto3.client('s3', aws_access_key_id=..., aws_secret_access_key=...)` | `boto3.Session(profile_name="...").client('s3')` |

#### What to change in `s3_client.py`

The change is **subtractive** — you remove `aws_access_key_id` and `aws_secret_access_key` from `boto3.client(...)`. When those are absent, `boto3` automatically searches for credentials in this order:
1. Environment variables
2. AWS config file / named profiles
3. IAM role (instance metadata, ECS task role, Lambda execution role)

This means the same code works both locally (via SSO profile) and on AWS (via instance role) without any code changes — you just configure the environment differently.

### Recommended path for this project

| Environment | Approach |
|---|---|
| Local development | AWS SSO profile via `aws configure sso` |
| CI/CD (GitHub Actions etc.) | OIDC-based role assumption (no stored secrets) |
| Production on AWS | EC2 instance profile / ECS task role / Lambda execution role |

The key principle: **your code should never own credentials**. The infrastructure should provide identity, and `boto3`'s credential chain handles the rest.
