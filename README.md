# Conference Room Booking System (AWS)

Python/Flask microservices on **AWS**: containers on **ECS Fargate**, images in **ECR**,
an **Application Load Balancer** out front, **Cloud Map** for the internal calls between
services, **SQS** for booking confirmations, **Secrets Manager** for secrets, **CloudWatch**
for logs, and **MongoDB Atlas** (free tier) for the NoSQL data. A **GitHub Actions**
pipeline builds, tests and deploys it.

> Built with AI assistance. If you hand this in, say so in your report and make sure you
> can explain the pipeline and a live code change in your video.

| Service | Folder | Reachable | What it does |
|---|---|---|---|
| Front-end | `services/frontend` | public (ALB `/`) | Pages: search, book, my bookings; admin: all bookings, weather demo |
| Weather Forecast | `services/weather` | public (ALB `/forecast*`) | Stand-alone API. Random temp on first call, stored and reused |
| Auth | `services/auth` | internal only | Register, login, bcrypt, JWT |
| Location & Room | `services/locations` | internal only | Locations, rooms, seed data, admin CRUD |
| Booking | `services/booking` | internal only | Availability, weather price, saves booking, sends to SQS |
| Notifier | `services/notifier` | internal only | Reads SQS and logs the confirmation email |

**Demo logins** (seeded): `admin@example.com` / `Admin123!` and `user@example.com` / `User123!`

---

## 1. Run it on your laptop (needs Docker Desktop)

```bash
docker compose up --build
```

- Website: http://localhost:8080
- Weather API: http://localhost:8002/forecast?location=London&date=2027-06-01

SQS is faked with localstack locally, so the booking → notifier flow works the same as on AWS.

Run the tests:

```bash
pip install -r requirements-dev.txt
cd services/booking && pip install -r requirements.txt && pytest -v   # repeat per service
cd ../.. && pytest -v tests/integration                                # with compose running
```

---

## 2. Get a free MongoDB Atlas database

1. Sign up at https://www.mongodb.com/cloud/atlas/register
2. Create a free **M0** cluster (pick an AWS region near you, e.g. London `eu-west-2`).
3. **Database Access:** add a user and password.
4. **Network Access:** allow `0.0.0.0/0` (any IP) so Fargate can reach it.
5. Copy the connection string — it looks like
   `mongodb+srv://USER:PASS@cluster0.xxxx.mongodb.net/?retryWrites=true&w=majority`

---

## 3. Put the code on GitHub

```bash
git init
git add .
git commit -m "Conference room booking system on AWS"
git branch -M main
git remote add origin https://github.com/<your-username>/conference-booking.git
git push -u origin main
```

The first push runs lint, unit and integration tests. The deploy jobs fail until steps 4–5 are done — that's expected.

---

## 4. Create the AWS resources (once, ~10 min)

1. In the AWS console, open **CloudShell** (the `>_` icon, top right).
2. In CloudShell:

```bash
git clone https://github.com/<your-username>/conference-booking.git
cd conference-booking
export MONGO_URI='mongodb+srv://...'   # the string from step 2
bash infra/setup-aws.sh
```

It makes the ECR repos and deploys the CloudFormation stack (cluster, load balancer,
service discovery, SQS, IAM, secrets). At the end it prints the website URL and two
**variables** for GitHub.

---

## 5. Let GitHub deploy to AWS (once)

Still in CloudShell:

```bash
bash infra/setup-github-oidc.sh <your-username>/conference-booking
```

It prints one **secret**. In GitHub, go to **Settings → Secrets and variables → Actions**:

| Type | Name | Value |
|---|---|---|
| Variable | `AWS_REGION` | from step 4 (e.g. `eu-west-2`) |
| Variable | `ECR_REGISTRY` | from step 4 (`<account>.dkr.ecr.<region>.amazonaws.com`) |
| Secret | `AWS_ROLE_ARN` | from step 5 |

Then **Actions → CI/CD → Run workflow**. The first run builds the images, creates the
ECS services and deploys them. When it's green, open the website URL. The footer shows
the deployed version (the commit SHA).

---

## 6. The pipeline (`.github/workflows/ci-cd.yml`)

| Stage | Runs on | What happens |
|---|---|---|
| 1. Lint | every push / PR | Black + Flake8 |
| 2. Unit tests | every push / PR | pytest per service (mongomock; moto fakes SQS; fakes for the other services) |
| 3. Integration tests | every push / PR | Docker Compose starts everything; full register → book → price journey |
| 4. Build + push | main only | One image per service, tagged with the commit SHA, pushed to ECR |
| 5. Deploy | main only | `infra/deploy.sh`: new task definition per service, then ECS rolling update |
| 6. Smoke test | main only | `scripts/smoke_test.sh` hits the live load balancer and checks the version |

**Rollback:** ECS runs with the *deployment circuit breaker* on, so if the new tasks fail
their health checks it puts the previous version back on its own — no manual step.

**Demo idea for the video:** change a surcharge band in `services/booking/pricing.py`
(and its test), or some text in `services/frontend/templates/index.html`. Push to main,
watch the stages go green, then refresh the site — the footer version changes.

---

## 7. How the pieces talk

- The **load balancer** sends `/` to the front-end and `/forecast*` to the weather API.
  Those are the only two services on the internet.
- Auth, locations and booking are **internal only**. Services find each other by name
  through Cloud Map: `http://auth.crb.local:8000`, `http://weather.crb.local:8000`, etc.
- Booking calls weather for the temperature, works out the price, saves the booking, and
  drops a message on **SQS**. The **notifier** reads that queue and logs the confirmation.
- Secrets (JWT key, Mongo URI, session key) live in **Secrets Manager** and are injected
  into the containers by ECS — they're never in the code or the images.

---

## 8. Costs and clean-up

- Two Fargate tasks are small but always on, plus the load balancer — roughly **$1.50–2 a day**.
- Atlas M0 and SQS at this scale are free.
- After marking: `bash infra/teardown.sh` removes the services and the stack.

## Troubleshooting

- **Deploy job fails on the very first run with "service not found":** it shouldn't —
  `deploy.sh` creates the services if they're missing. If a single service fails to start,
  check its log in CloudWatch under `/ecs/crb`.
- **Tasks keep restarting:** usually the Mongo URI or Atlas network access. Check the
  `crb/mongo-uri` secret and that Atlas allows `0.0.0.0/0`.
- **`AccessDenied` in the pipeline:** check the `AWS_ROLE_ARN` secret and that step 5 ran
  with the right `<user>/<repo>`.
- **Logs:** CloudWatch → log group `/ecs/crb`. The notifier stream shows each confirmation.
