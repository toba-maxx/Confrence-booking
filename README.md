# Conference Room Booking System

This is my implementation for the DevOps and Microservices assignment. It is a web app that lets people book conference rooms in different cities for a whole day. The twist in the brief is that the price of a room changes with the weather: rooms are kept at 20 degrees, so if the forecast for that day is hotter or colder, a surcharge is added to cover the extra heating or cooling.

I built it as six small services instead of one big program. Each service does one job and runs in its own container. They run on Amazon Web Services and a GitHub Actions pipeline tests and deploys them automatically.

## What the system does

A visitor can browse rooms and see the price for a date. To actually book, they have to log in. Once they book a room for a day, nobody else can book that same room on that day. Admins get an extra page that lists every booking.

The price works like this. When you look at a room for a date, the booking service asks the weather service for that day's temperature, checks how far it is from 20 degrees, and adds a surcharge:

- within 2 degrees of 20: no surcharge
- 3 to 5 degrees off: +10%
- 6 to 10 degrees off: +20%
- 11 to 20 degrees off: +30%
- more than 20 degrees off: +50%

The weather service makes up the temperature (the brief said real weather data was not needed). The important rule is that the first time it is asked about a city and date it picks a random number, saves it, and from then on it always gives back that same saved number. So the price for a booking never changes once it is made.

## The six services

| Service | What it does | Who can reach it |
|---|---|---|
| Front end | The web pages people see and click (built with Flask and Jinja2 templates) | Public |
| Weather | A small API that returns the forecast as JSON. Works on its own | Public |
| Auth | Sign up and log in. Hashes passwords and hands out login tokens (JWT) | Internal only |
| Location and Room | Holds the cities and rooms, and loads the starting data | Internal only |
| Booking | Checks a room is free, works out the price, saves the booking | Internal only |
| Notifier | A background worker that sends the booking confirmation | Internal only |

Only the front end and the weather API are open to the internet. The other four sit behind them and are not reachable from outside. The weather API is public on its own because the brief asked for it to be a standalone service that anyone can call.

To log in and try it, the system comes with two accounts already set up:

- Admin: `admin@example.com` / `Admin123!`
- Normal user: `user@example.com` / `User123!`

## How I used NoSQL

The data is stored in MongoDB, which is a NoSQL database. I used it because the things this app stores (a forecast, a booking, a room) are simple, self contained records that are looked up by a key, like "the forecast for London on this date". There is no need for the joins and fixed tables that a relational database like PostgreSQL is built for. Each service has its own separate database, so no service can reach into another one's data directly.

I used MongoDB Atlas, which is MongoDB's own hosted free tier, rather than running a database server myself.

## The AWS parts and why I picked them

| Piece | AWS service | Why |
|---|---|---|
| Running the containers | ECS Fargate | Runs containers without me having to manage any servers |
| Storing the container images | ECR | AWS's own image store, so Fargate can pull from it easily |
| Sending traffic to the right service | Application Load Balancer | One public entry point that routes by the web address |
| Services finding each other | Cloud Map | Gives each internal service a name like `auth.crb.local` |
| The confirmation message | SQS | A queue, so booking does not have to wait for the email to be sent |
| Keeping secrets out of the code | Secrets Manager | Holds the database password and login key |
| Logs | CloudWatch | Where I can read what each service is doing |

When someone books a room, the booking service drops a short message onto the SQS queue and carries on. The notifier picks the message up in the background and logs the confirmation. Splitting it this way means a slow email would never hold up the booking.

## Running it on your own machine

You need Docker Desktop. From the project folder:

```bash
docker compose up --build
```

Then open http://localhost:8080 for the website, or http://localhost:8002/forecast?location=London&date=2027-06-01 to call the weather API directly.

When running locally, the SQS queue is faked with a tool called localstack, so the booking and notifier still talk to each other the same way they do on AWS.

To run the tests:

```bash
pip install -r requirements-dev.txt
cd services/booking && pip install -r requirements.txt && pytest -v
cd ../.. && pytest -v tests/integration
```

## Putting it on AWS

I only had to do this setup once. The short version:

1. Make a free MongoDB Atlas database and copy its connection string. Allow connections from any address so AWS can reach it.
2. In a terminal signed in to AWS, run `bash infra/setup-aws.sh`. This creates the image stores and builds all the AWS infrastructure (the cluster, load balancer, queue, secrets, permissions). It prints two settings to add to GitHub.
3. Run `bash infra/setup-github-oidc.sh <your-user>/<your-repo>`. This sets up a safe way for GitHub to log in to AWS without storing any password. It prints one more setting.
4. Add those three settings to the GitHub repo under Settings, then start the pipeline.

The full step by step with the exact commands is in `infra/` and in my report.

## The CI/CD pipeline

The pipeline lives in `.github/workflows/ci-cd.yml` and runs by itself every time I push code. It goes through these stages in order:

1. **Check the code style** with Black and Flake8.
2. **Unit tests**: each service is tested on its own, with fake versions of the database and the other services so the tests are quick.
3. **Integration tests**: Docker Compose starts the whole system and a test signs up, logs in, and books a room to prove the services work together.
4. **Build and push**: each service is built into an image, labelled with the commit it came from, and pushed to ECR.
5. **Deploy**: the new images are rolled out onto ECS.
6. **Smoke test**: a quick check against the live site to confirm the new version is actually up.

If a new version fails its health checks while deploying, ECS automatically puts the old working version back. I did not have to write that rollback myself, it is a setting on the service.

A good thing to show for the demo: change a surcharge band in `services/booking/pricing.py`, or some wording on a page, push it, watch the pipeline run, and then refresh the site to see the version at the bottom of the page change.

## Cost and shutting it down

The two always-on containers and the load balancer cost roughly 1.50 to 2 dollars a day. The Atlas database and the queue are free at this size. When I am finished, `bash infra/teardown.sh` removes everything so it stops costing anything.

## If something goes wrong

- If a service keeps restarting, it is almost always the database connection. Check the Mongo connection string and that Atlas is allowing connections from any address.
- If the pipeline fails with a permissions error, check the GitHub settings from the setup steps are correct.
- To see what a service is doing, look at the `/ecs/crb` log group in CloudWatch. The notifier's log shows each booking confirmation.

## A note on how this was built

I used AI assistance while building this project. I understand how each part works and can explain the architecture, the services, and the pipeline.
