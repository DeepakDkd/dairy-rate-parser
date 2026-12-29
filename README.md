# Dairy Rate Parser (`dairy-rate-parser`)

FastAPI microservice for extracting milk procurement rate charts (**Fat × LR** or **Fat × SNF**) from multi-image phone photos, scanned sheets, and PDFs into sectioned JSON matrices.

## Local Setup

```powershell
cd dairy-rate-parser
if (!(Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt "pytest>=8.3.0"
if (!(Test-Path .env)) { Copy-Item .env.example .env }
uvicorn main:app --reload --port 8000
```

For a fresh installation, replace the example secret with the same private `RATE_PARSER_SECRET_KEY` used in Dairy-Mate's `.env`. Keep existing configured files when restarting. Set `RATE_PARSER_URL=http://127.0.0.1:8000` and `RATE_CHART_APP_URL=http://127.0.0.1:3000` in Dairy-Mate and run both services. Interactive OpenAPI docs are at `http://localhost:8000/docs`.

The parse endpoint requires bearer authentication. Callbacks to Dairy-Mate's `/api/rate-chart/webhook` use `X-Parser-Signature`, the lowercase HMAC-SHA256 hex digest of the raw JSON request bytes. Verify before decoding. Callback requests omit the bearer secret. Failed delivery retries with exponential backoff.

## Endpoints

- `GET /health` — public process health check. OCR loads on the first image. Avoid periodic pings when scaling to zero.
- `POST /api/v1/parse?mode=sync` — DairyMate's default. Returns the completed result as HTTP 200 JSON. The shared request still validates the app origin and webhook URL but sends no callback.
- `POST /api/v1/parse?mode=async` — Returns HTTP 202 and posts the signed result to `webhook_url`. Omitting the query parameter preserves this original API behavior.
- `POST /api/v1/parse-sync` — Synchronous multipart upload for local testing & direct inspection

Set `RATE_PARSER_MODE=sync` or `async` on the Next.js server and restart it. Use sync on request-based Cloud Run. Async requires a host that keeps background work running after the response.

Jobs accept up to eight pages total. Images, embedded scans and scanned page renders (180 dpi) are limited to 6000 pixels per side and 16 megapixels. Split longer PDFs or export smaller pages before retrying. Digital tables are extracted directly.

## Running Tests

```powershell
python -m pytest tests -v
```

## Lambda Function URL (manual deployment)

Use the Dockerfile's `lambda` target for Lambda only. The [AWS Lambda Web Adapter](https://github.com/aws/aws-lambda-web-adapter) forwards Function URL events to Uvicorn on port 8000 and probes `/health`. Default Docker builds and local Python still run the original server.

### Build and push

Use PowerShell in this repository with Docker Desktop in Linux mode and AWS CLI v2 signed in to the intended account. Use a deployment identity allowed to push images and create the function, not DairyMate's S3 user. Check the account before continuing. Create the private ECR repository once.

```powershell
aws sts get-caller-identity
$region = "ap-south-1"
$name = "dairy-rate-parser"
$account = aws sts get-caller-identity --query Account --output text
$registry = "$account.dkr.ecr.$region.amazonaws.com"
$tag = Get-Date -Format "yyyyMMddHHmmss"
$image = "$registry/${name}:$tag"
aws ecr create-repository --repository-name $name --region $region
aws ecr get-login-password --region $region | docker login --username AWS --password-stdin $registry
docker buildx build --target lambda --platform linux/amd64 --provenance=false --load -t $image .
docker push $image
Write-Output $image
```

### Configure in the Lambda console

1. Select **Mumbai (ap-south-1) → Lambda → Create function → Container image**. Name it `dairy-rate-parser`. Browse ECR and select the tag printed above. Choose **x86_64**. Leave entry point, command and working directory overrides empty.
2. Under Permissions create a new execution role with basic Lambda permissions (trust principal `lambda.amazonaws.com`, managed policy `AWSLambdaBasicExecutionRole`). Leave the function outside a VPC for outbound HTTPS. No S3 policy, AWS keys, database URL, additional layer or API Gateway is required.
3. In **Configuration → General configuration → Edit**, choose **2048 MB**, **3 min 0 sec** and the default **512 MB** temporary storage. In **Configuration → Concurrency** reserve **2** and leave provisioned concurrency disabled. If the account cannot reserve two while leaving 100 unreserved, request a regional quota increase before going live.
4. In **Configuration → Environment variables**, set `ENVIRONMENT=production`, `RATE_CHART_APP_URL=https://dairy-mate.vercel.app` (exact HTTPS origin) and `RATE_PARSER_SECRET_KEY` to the same random single-line secret as the Next.js server, at least 32 characters. Enter the secret privately. Leave port and adapter settings at their image defaults.
5. In **Configuration → Function URL → Create function URL**, use **NONE** auth, **BUFFERED** invocation and no CORS. The console adds the [public invocation policy](https://docs.aws.amazon.com/lambda/latest/dg/urls-auth.html). This permits public traffic and billable invocations. FastAPI still requires the bearer secret on all parse routes. AWS_IAM would require SigV4 signing changes to DairyMate.

### Verify before connecting DairyMate

Copy the function URL into PowerShell. The first command should return healthy JSON. The second should return HTTP 401.

```powershell
$url = "https://YOUR-ID.lambda-url.ap-south-1.on.aws"
Invoke-RestMethod "$url/health"
curl.exe -i -X POST "$url/api/v1/parse?mode=sync" -H "Content-Type: application/json" -d "{}"
```

In a trusted local API client, POST to `$url/api/v1/parse-sync` with bearer authentication and both sample JPEGs as repeated multipart `files` fields. Check for `READY_FOR_REVIEW`, 114 cow prices and 300 buffalo prices. Check CloudWatch REPORT lines for Init Duration, Duration and Max Memory Used. Compare cold and warm requests. The [buffered limit](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html) is 6 MB each way including the event or response envelope. The parser limits source files to 4 MiB combined.

Only after verification, configure the Next.js server with `RATE_PARSER_URL` equal to the Function URL origin, `RATE_PARSER_MODE=sync`, and matching `RATE_PARSER_SECRET_KEY` and `RATE_CHART_APP_URL`. The app posts small JSON jobs with signed download links. Confirm an upload reaches review within the app's 150-second fetch timeout. Lambda's 180-second timeout does not extend that deadline. Keep async webhooks on a background-capable host because Lambda can freeze work after a 202 response.

For updates, push a new tag and select **Deploy new image** in Lambda. Preserve the image digest in ECR while it is in use.

## Optional future Cloud Run deployment

Deployment is paused. Local development requires no Google Cloud account or billing. Run these steps only after new approval.

Use PowerShell in this directory, Docker Desktop with Linux containers, the Google Cloud CLI and a billing-enabled project. Choose Mumbai for proximity to DairyMate. The following commands create resources. Run the setup once with an authorized project administrator.

```powershell
gcloud auth login
$project = "REPLACE_WITH_PROJECT_ID"
$region = "asia-south1"
$service = "dairy-rate-parser"
$account = "rate-parser@$project.iam.gserviceaccount.com"
$origin = "https://dairy-mate.vercel.app"
gcloud config set project $project
gcloud services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com iam.googleapis.com
gcloud artifacts repositories create dairy --repository-format=docker --location=$region
gcloud iam service-accounts create rate-parser
```

In **Secret Manager → Create secret**, name the secret `rate-parser-key`. Paste the same random, single-line `RATE_PARSER_SECRET_KEY` as Vercel (at least 32 characters, no surrounding quotes). Use automatic replication. The commands below assume version 1. Only grant the runtime account access to this secret.

```powershell
gcloud secrets add-iam-policy-binding rate-parser-key --member="serviceAccount:$account" --role=roles/secretmanager.secretAccessor
gcloud auth configure-docker "$region-docker.pkg.dev"
$tag = Get-Date -Format "yyyyMMddHHmmss"
$image = "$region-docker.pkg.dev/$project/dairy/${service}:$tag"
docker build --platform linux/amd64 -t $image .
docker push $image
gcloud run deploy $service --image=$image --region=$region --service-account=$account --port=8080 --cpu=1 --memory=1Gi --min=0 --max=2 --concurrency=1 --timeout=180s --cpu-throttling --no-cpu-boost --allow-unauthenticated --set-env-vars="ENVIRONMENT=production,RATE_CHART_APP_URL=$origin" --set-secrets="RATE_PARSER_SECRET_KEY=rate-parser-key:1"
$url = gcloud run services describe $service --region=$region --format="value(status.url)"
Write-Output $url
Invoke-RestMethod "$url/health"
curl.exe -i -X POST "$url/api/v1/parse?mode=sync" -H "Content-Type: application/json" -d "{}"
```

Expect healthy JSON and HTTP 401 respectively. Cloud Run supplies `PORT`. Public invocation lets Vercel use the existing application bearer token. The parser validates the token and restricts source and callback URLs to the configured HTTPS origin. Public requests can still consume compute. No AWS credentials or database URL belong on the parser.

In Vercel Production set `RATE_PARSER_URL` to the printed service origin, `RATE_CHART_APP_URL` to `https://dairy-mate.vercel.app`, `RATE_PARSER_MODE=sync` and `RATE_PARSER_SECRET_KEY` to the matching secret. Redeploy DairyMate and test an isolated chart through review. Confirm the signed source routes respond directly without redirects.

The current Next.js sync fetch expires at 150 seconds inside a 180-second route. Budget for cold start and file downloads within 150 seconds. Large batches can time out. Async returns 202 before OCR and needs CPU after the response, so use it only on a suitable host. Defaults are `HTTP_TIMEOUT_SECONDS=30` per network operation and `WEBHOOK_MAX_RETRIES=3`.

Build locally to avoid Cloud Build usage. Keep the registry in the same region and monitor retained images, network egress and secret access. Review [Cloud Run pricing](https://cloud.google.com/run/pricing) and [registry pricing](https://cloud.google.com/artifact-registry/pricing). Set billing alerts. Scaling limits do not cap total spend.

## Deployment and integration checks

The Docker image defaults to `ENVIRONMENT=production`. Supply a private random `RATE_PARSER_SECRET_KEY` of at least 32 characters shared with Dairy-Mate, and the same `RATE_CHART_APP_URL` HTTPS origin on both services. Inject settings at runtime. The Docker build excludes local environment files. Python deployments outside Docker must explicitly set `ENVIRONMENT=production`.

Async jobs accept only Dairy-Mate source links under `/api/rate-chart/source/{id}` and the matching `/api/rate-chart/webhook`. Redirects and filesystem sources are unsupported. For local development leave the parser's `RATE_CHART_APP_URL` unset to allow a shared loopback origin. Use the multipart preview endpoint for local files. Both endpoints limit input to eight files and 4 MiB combined.

With this service running locally on port 8000, follow Phase 8 in the sibling Dairy-Mate repository's `docs/RATE_PARSER_SPEC.md` to exercise signed downloads, OCR, callback and seller pricing on a demo database.
