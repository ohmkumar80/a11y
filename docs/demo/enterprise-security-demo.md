# Demo: your files and your AI in your own accounts

For the customer meeting around 2026-12-08. About 15 minutes. Rehearse it once end to end on the same environment you will show.
Plan 3.22, ADR 0027, stories US-290 to US-303.

**The point to land:** the customer's documents are stored only in a bucket the customer owns, the AI that reads them is a model
the customer chose, nothing falls back to our servers or our AI if theirs stops, and every change is recorded and emailed.

## Before the meeting (one-time setup)

### 1. A sandbox bucket in an AWS account you control
Use a throw-away account or a dedicated bucket. Replace the names. The policy below is the same one the product shows on the storage
page, filled in with the organisation id, so you can also copy it from there.

```sh
BUCKET=a11y-demo-sandbox-$RANDOM
REGION=eu-west-1
aws s3api create-bucket --bucket $BUCKET --region $REGION \
  --create-bucket-configuration LocationConstraint=$REGION
aws s3api put-public-access-block --bucket $BUCKET \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws iam create-user --user-name a11y-demo-sandbox
aws iam create-access-key --user-name a11y-demo-sandbox      # keep the two values; shown once
```

Then attach the policy from the storage page (Settings, Security, Your own storage, "Permissions to give the key"):

```sh
aws iam put-user-policy --user-name a11y-demo-sandbox --policy-name a11y-prefix-only --policy-document file://policy.json
```

The policy allows `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject` on `arn:aws:s3:::BUCKET/a11y/<organisation id>/*` and
`s3:ListBucket` on the bucket with the same prefix condition. Nothing else.

### 2. The demo organisation
- Sign in as the Super Admin and make sure the demo organisation is on the **Enterprise** plan (on a development stack, restarting the API re-seeds the demo organisation back to Growth, so check this just before you start) (it carries `byo_storage` and
  `byok_ai`). In `/admin` > Organisations change its plan if needed.
- The organisation's administrator is the person who will present. Make sure they know their password: changes ask for it again.
- `/admin` > Settings: documents feature flag on; for the AI part, `ai.route.doc_fix_suggest` (text) and, if you will show pictures,
  `ai.route.alt_text` must have a platform model **or** you will use "own models only" and need nothing here.
- `/org/data-policy`: if you will show AI on documents, switch **AI on documents** on (the plan control `can_enable_ai` must be on
  for the organisation in `/admin` > Settings > `data.controls`).

### 3. A model endpoint to show
Any one of these works, in order of least effort:
1. An **Anthropic** or **OpenAI** key you can show on screen (text and image).
2. The company's **OpenAI-compatible** gateway (public HTTPS), for example a hosted vLLM, Azure AI Foundry or OpenRouter address.
3. A model on a laptop is **not** possible on the live site: only public HTTPS addresses are accepted, on purpose.

Have the key and model name ready in a password manager, not in a file on screen.

### 4. Test data
A short PDF with a few accessibility problems (a missing title, a picture without a description). `fixtures/` has some. Keep one
that is clean as a second file.

### 5. Local rehearsal without AWS (optional)
On a developer machine the local S3-compatible store can play the customer's bucket. In `.env` set `SCAN_DEV_ALLOW_HOSTS=s3`
(development only; the API refuses it in production), restart the stack, then create a second bucket:

```sh
docker compose exec api python -c "import boto3,os;c=boto3.client('s3',endpoint_url='http://s3:9000',aws_access_key_id=os.environ['S3_ACCESS_KEY'],aws_secret_access_key=os.environ['S3_SECRET_KEY'],region_name='us-east-1');c.create_bucket(Bucket='customer-demo')"
```

Use endpoint `http://s3:9000`, bucket `customer-demo`, region `us-east-1` and the store's own key and secret.

## The script

| # | Do | Say | What they see |
|---|---|---|---|
| 1 | Open **Organisation > Security: your own storage and AI** | "Large customers ask two things: where do our files live, and which AI sees them. This page answers both, and shows every change." | Three cards, each with its state in words: Not set up, Not set up, In force. Recent changes below. |
| 2 | **Your own storage**. Show the policy to copy | "We never ask for more than put, get and delete in one folder of your bucket." | The least-privilege policy, with their organisation folder `a11y/<id>/`. |
| 3 | Enter bucket, region, key and secret. Enter the password. **Test and connect** | "The key is encrypted and never shown again. It will not save unless a real test passes." | Status becomes Connected and healthy; fields are empty; only the last four characters of the key id show. |
| 4 | Show a **failed test** first if you want drama: type a wrong secret and press Test connection | "It tells you exactly what is wrong." | A message names the step and the fix; focus moves to it. |
| 5 | **Documents**: upload the PDF | "Uploads are checked for malware, then stored." | The file passes the safety checks. |
| 6 | In the **AWS console** open the bucket, folder `a11y/<id>/documents/...` | "This is your file in your bucket. It is encrypted by us before it leaves, so it is unreadable without our key." | One object, unreadable. Show `/admin` > Documents: the platform's own store holds nothing for it. |
| 7 | Run a check on the file, open **Fix problems** | "Everything we do reads from and writes to your bucket." | Findings, a fixed copy; the new object appears in the same folder. |
| 8 | **The failure**: in IAM, deactivate the access key. Upload another file | "Now your bucket is unreachable. We do not quietly keep the file on our servers." | The upload is refused with "Access denied ... Nothing was stored on our servers instead." An email arrives for each administrator once. The storage page shows a warning. Credits are returned for any job that was running. |
| 9 | Reactivate the key. Press **Test connection** | "One click clears it." | Healthy again. |
| 10 | **Your own AI models**: Add a model. Name it, choose the provider (Anthropic, Azure OpenAI or OpenAI-compatible), paste the address as the provider shows it, enter the key and model name. Tick **Text**. **Save**, then **Test** | "Your model, your key, your bill. The address must be public HTTPS and is checked again before every call." | "The model answered 'ready' using N tokens in N ms." |
| 11 | Add a second model that can read pictures and tick **Text** and **Image**, or tick Image on the first | "A model is added once. Tick what it can do." | One entry per model. Under **Default model for each kind** choose which one is tried first for text and for images. |
| 12 | Tick **Audio** or **Video** on a model and test | "Audio and video arrive with the next phase. You can tick them and check the connection today." | The test lists each kind: sample calls for text and image, a connection check for audio and video. |
| 13 | Tick **Use only my own models** | "With this on, nothing ever reaches our AI, even if your model is down. The AI step is skipped with a message." | The platform fallback box switches off. |
| 14 | `/org/data-policy` > AI on documents on. Then a document > **Suggest fixes with AI** | "The drafts come from your model." | Drafts marked as AI drafts. In the activity list: the model call is metered as the customer's own. |
| 15 | Back to **Security**. Read the activity list | "Every change: who, what, when. Each one asked for the password again and was emailed to every administrator." | The list; open the email. |
| 16 | Sign in as the Super Admin: **/admin > Enterprise security** | "On our side we can see who uses it, how it is doing, and stop it if we must." | The table, the switches. Do not switch anything off during the meeting unless you want to show it (a reason is required). |

## Things to say if asked
- **Can you read our files?** Only when a job needs them, using the key you gave us, and only under `a11y/<id>/`. They are also
  encrypted with our own per-file key, so the bucket alone holds ciphertext. If you want to read them yourselves we would add your own
  encryption key option; that is an open decision.
- **What happens when we leave?** Disconnecting stops new files going there. Files already there stay in your bucket and we keep the
  encrypted key only to read and delete them, until they expire. When none are left the key is removed.
- **Can your staff open our files?** Not in your own bucket: human review is refused for those files.
- **Are reports and screenshots in our bucket too?** Not yet. Uploaded files, scanned originals and fixed copies are. Web-scan
  reports and screenshots are still kept by us; this is on the follow-on list.
- **Roles and SSO?** SSO, SCIM and IP allow-lists are planned for the same page.
- **Bedrock, Azure OpenAI?** Azure OpenAI works today. Bedrock follows with its adapter.

## If something goes wrong on the day
- *Test says "unreachable":* the endpoint must be public HTTPS on port 443 (or leave it empty for Amazon S3). Check the region.
- *"Access denied when writing":* the policy is not attached, or the bucket name in it is not the one entered.
- *"The bucket is in a different region":* correct the region on the form.
- *The model test fails with "authentication":* the key was copied with a space; paste it again.
- *No AI drafts:* the organisation's data policy has AI on documents off, or the plan does not allow it.
- *Everything else:* `/admin` > Enterprise security shows what the platform sees for the organisation; `/admin` > Operations has the
  runbooks.
