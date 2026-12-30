# Deployment examples

Reference templates for container/cloud deployments. **Nothing here is wired
up in this repo** — the ECS/Kubernetes resources, `startup_helper.sh`,
`health-check-script.sh`, and the Prometheus metrics named below do not exist
yet. For what the engine actually does today, see [operations.md](operations.md).


## 1. Docker Production Image Build

### Base Image
```dockerfile
FROM python:3.11-slim

# Create app directory
WORKDIR /app

# Install the tested packages, checked against their checksums
COPY nra-tax-engine/requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

# Copy source code
COPY nra-tax-engine/ .

# Create non-root user
RUN useradd --create-home --shell /bin/bash app
USER app

# Expose port
EXPOSE 8000

# Healthcheck
HEALTHCHECK --interval=30s --timeout=3s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/v1/healthz')"]

# Start command
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

### Build Command
```bash
docker build -t quadtax:latest .
docker run --shm-size=256m -v quadtax-data:/app/outputs --env-file .env quadtax:latest
```

## 2. Secrets Management

### HashiCorp Vault Integration
```bash
# Retrieve secrets from Vault
export QUADTAX_API_KEY=$(vault kv get -field=api_key secret/quadtax/prod)
export QUADTAX_STORAGE_KEY=$(vault kv get -field=storage_key secret/quadtax/prod)
export OPENAI_API_KEY=$(vault kv get -field=api_key secret/openai/prod)

# Start with injected secrets
./startup_helper.sh
```

### AWS Secrets Manager Alternative
```bash
# Retrieve from AWS Secrets Manager
aws secretsmanager get-secret-value --secret-id quadtax/prod \
 --query SecretString --output text | jq -r '.QUADTAX_API_KEY'
```

### Kubernetes Secret Reference
```yaml
apiVersion: v1
kind: Secret
metadata:
  name: quadtax-secrets
type: Opaque
data:
  QUADTAX_API_KEY: base64-encoded-key
  QUADTAX_STORAGE_KEY: base64-encoded-key
  OPENAI_API_KEY: base64-encoded-key
```

## 3. Zero-Downtime Deployment Script

### Blue-Green Deployment (AWS ECS)
```bash
#!/bin/bash
set -euo pipefail

CLUSTER="quadtax-prod"
SERVICE="tax-engine"
NEW_TASK_DEF="$(aws ecs register-task-definition \
 --family tax-engine \
 --container-definitions file://new-task-def.json \
 --query taskDefinition.taskDefinitionArn \
 --output text)"

# Deploy new task definition
aws ecs update-service \
 --cluster $CLUSTER \
 --service $SERVICE \
 --task-definition $NEW_TASK_DEF \
 --deployment-configuration maximumPercent=200,minimumHealthyPercent=100

# Wait for stability
aws ecs wait services-stable --cluster $CLUSTER --services $SERVICE

# Optional: Rollback on health check failures
if ! ./health-check-script.sh; then
  echo "Health check failed - initiating rollback"
  aws ecs update-service \
   --cluster $CLUSTER \
   --service $SERVICE \
   --task-definition "$(aws ecs describe-services --cluster $CLUSTER --services $SERVICE \
    --query services[0].deployments[0].taskDefinition --output text)"
  exit 1
fi
```

### Canary Deployment (Kubernetes)
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: quadtax-canary
spec:
  replicas: 2  # 20% of total capacity
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 25%
      maxUnavailable: 0
  selector:
    matchLabels:
      app: quadtax
      version: canary
  template:
    metadata:
      labels:
        app: quadtax
        version: canary
    spec:
      containers:
      - name: tax-engine
        image: quadtax:canary
        envFrom:
        - secretRef:
            name: quadtax-secrets
        readinessProbe:
          httpGet:
            path: /api/v1/healthz
            port: 8000
          initialDelaySeconds: 30
          periodSeconds: 10
```

## 4. Auto-Scale Configuration

### AWS Application Auto Scaling
```bash
# Register scalable target
aws application-autoscaling register-scalable-target \
 --service-namespace ecs \
 --resource-id service/$CLUSTER/$SERVICE \
 --scalable-dimension ecs:service:DesiredCount \
 --min-capacity 3 \
 --max-capacity 20

# Create scaling policy
aws application-autoscaling put-scaling-policy \
 --policy-name quadtax-cpu-utilization \
 --service-namespace ecs \
 --resource-id service/$CLUSTER/$SERVICE \
 --scalable-dimension ecs:service:DesiredCount \
 --policy-type TargetTrackingScaling \
 --target-tracking-scaling-policy-configuration file://cpu-target-tracking.json
```

### CPU Target Tracking Policy (cpu-target-tracking.json)
```json
{
  "TargetValue": 70.0,
  "PredefinedMetricSpecification": {
    "PredefinedMetricType": "ECSServiceAverageCPUUtilization"
  },
  "ScaleOutCooldown": 60,
  "ScaleInCooldown": 300
}
```

## 5. Monitoring & Alerting

### Key Metrics to Monitor
- **Health endpoint status**: Alert if `/api/v1/healthz` returns degraded
- **LLM call latency**: P95 < 2s for extraction calls
- **Error rate**: < 1% for 5xx responses
- **Cache hit rate**: > 80% for extraction cache
- **Request rate**: Alert if > 80% of rate limit sustained

### Sample Prometheus Alert Rules
```yaml
groups:
- name: quadtax-alerts
  rules:
  - alert: QuadTaxHealthDegraded
    expr: quadtax_health_status{status="degraded"} == 1
    for: 2m
    labels:
      severity: critical
    annotations:
      summary: "QuadTax health degraded"
      description: "Health check returning degraded status for {{ $value }} minutes"

  - alert: QuadTaxHighErrorRate
    expr: rate(quadtax_http_errors_total[5m]) > 0.01
    for: 5m
    labels:
      severity: warning
    annotations:
      summary: "High error rate on QuadTax"
      description: "Error rate is {{ $value }}% over 5m"

  - alert: QuadTaxLowCacheHitRate
    expr: quadtax_cache_hits_total / (quadtax_cache_hits_total + quadtax_cache_misses_total) < 0.8
    for: 15m
    labels:
      severity: warning
    annotations:
      summary: "Low cache hit rate"
      description: "Cache hit rate is {{ $value }}%, target >80%"
```

## 6. Log Rotation & Retention

### Systemd Journal Configuration (/etc/systemd/journald.conf)
```ini
Storage=persistent
SystemMaxUse=2G
SystemMaxFileSize=50M
MaxRetentionMonth=3
```

### Application Log Rotation (logrotate.conf)
```
/var/log/quadtax/*.log {
    daily
    rotate 14
    compress
    delaycompress
    missingok
    notifempty
    create 0640 app adm
    sharedscripts
    postrotate
        systemctl reload quadtax >/dev/null 2>&1 || true
    endscript
}
```

## 7. Backup & Disaster Recovery

Back up two things: `QUADTAX_ACCOUNTS_DB` once a day (signed consents must be kept), and
`QUADTAX_STORAGE_KEY` once, somewhere else. The code is in git, and returns live for 24
hours. Do not back up `QUADTAX_FILINGS_DIR` or `QUADTAX_AUDIT_DIR`:
copies would outlive the filer's request to delete them.

## 8. Security Hardening Checklist

### Container Security
- [ ] Run as non-root user (UID 1000+)
- [ ] Drop all Linux capabilities, add only NET_BIND_SERVICE
- [ ] Read-only root filesystem
- [ ] No new privileges: true
- [ ] Seccomp profile: docker-default

### Network Security
- [ ] Service mesh mTLS between client and API
- [ ] API Gateway rate limiting (secondary defense)
- [ ] CORS restricted to known domains
- [ ] Security headers enforced (X-Frame-Options, etc.)

### Data Protection
- [ ] `QUADTAX_STORAGE_KEY` set and a copy kept safe; `QUADTAX_SITE_URL` is the real address
- [ ] `QUADTAX_ACCOUNTS_DB` on a disk that survives a deploy and is backed up
- [ ] `python -m src.cli test-alert` arrived; an outside monitor calls `/api/health`
- [ ] TLS 1.3 enforced for all external connections
- [ ] Secrets injected at runtime, never in image layers
