# Optional: deploying TRACE on AWS

TRACE runs entirely on a laptop; AWS is optional. Prices change, so **check the AWS Pricing Calculator (https://calculator.aws) before creating anything**, set a billing alarm, and delete resources after your demo.

## Option A (simplest): one EC2 instance with Docker Compose

1. Launch an EC2 instance (Ubuntu 24.04, 2 vCPU / 4 GB RAM, e.g. a t3.medium), 20 GB gp3 disk.
2. Security group: allow SSH (22) from your IP only, and 8080 (UI) from your IP or the examiners' network. Do not expose 5432/6379.
3. Install Docker: `sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 && sudo usermod -aG docker ubuntu` (log out and back in).
4. `git clone <repo> && cd TRACE && cp .env.example .env` and set keys if you want real LLM output.
5. Remove the `ports:` entries for `db` and `redis` in `infrastructure/docker-compose.yml`, then `docker compose -f infrastructure/docker-compose.yml up -d --build`.
6. Open `http://<public-ip>:8080`.
7. Stop the instance when not demoing (you still pay for the disk); terminate it afterwards.

## Option B: managed services (closer to production)

| Component | AWS service |
|---|---|
| API + worker containers | ECS on Fargate (two services from the same image, different commands) |
| PostgreSQL + pgvector | Amazon RDS for PostgreSQL (pgvector is a supported extension; confirm for your engine version) |
| Redis | Amazon ElastiCache for Redis |
| Frontend | S3 static hosting + CloudFront, with `/api/*` routed to an Application Load Balancer |
| Secrets | AWS Secrets Manager or SSM Parameter Store, injected as environment variables |
| Images | Amazon ECR; GitHub Actions can push on every tag |
| Logs | CloudWatch Logs |

This costs noticeably more than Option A because RDS, ElastiCache, the load balancer and Fargate are billed continuously. For a student demo, Option A is recommended.

## Checklist

- [ ] Billing alarm configured
- [ ] No database or Redis port open to the internet
- [ ] API keys only in `.env` / Secrets Manager, never committed
- [ ] Resources deleted after the evaluation
