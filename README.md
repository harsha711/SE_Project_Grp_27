# Howl2Go

<div align="center">

![Howl2Go Logo](https://img.shields.io/badge/🍔_Howl2Go-Food_Discovery-orange?style=for-the-badge)

**AI-Powered Food Discovery Platform**

*Crave it. Find it. Instantly.*

[![Watch the demo](https://img.youtube.com/vi/VIDEO_ID_HERE/0.jpg)](https://drive.google.com/file/d/1GpH5jJUv2xHC_xYNScsTxllGcykTA2Hj/view?usp=drive_link)

<!-- Build & Quality Badges -->
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

<!-- Technology Badges -->
[![Next.js](https://img.shields.io/badge/Next.js-15-black?logo=next.js)](https://nextjs.org/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react)](https://reactjs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript)](https://www.typescriptlang.org/)
[![Node.js](https://img.shields.io/badge/Node.js-18+-339933?logo=node.js)](https://nodejs.org/)
[![Express](https://img.shields.io/badge/Express-5-000000?logo=express)](https://expressjs.com/)
[![MongoDB](https://img.shields.io/badge/MongoDB-Atlas-47A248?logo=mongodb)](https://www.mongodb.com/)

<!-- Frontend Stack -->
[![Tailwind CSS](https://img.shields.io/badge/Tailwind-4-06B6D4?logo=tailwindcss)](https://tailwindcss.com/)
[![Framer Motion](https://img.shields.io/badge/Framer-Motion-BC4DD4?logo=framer)](https://www.framer.com/motion/)
[![Jest](https://img.shields.io/badge/Jest-30-C21325?logo=jest)](https://jestjs.io/)
[![Testing Library](https://img.shields.io/badge/Testing_Library-React-E33332?logo=testinglibrary)](https://testing-library.com/)

<!-- Code Quality & Tools -->
[![ESLint](https://img.shields.io/badge/ESLint-Enabled-4B32C3?logo=eslint)](https://eslint.org/)
[![Prettier](https://img.shields.io/badge/Prettier-Enabled-F7B93E?logo=prettier)](https://prettier.io/)
[![Husky](https://img.shields.io/badge/Husky-Git_Hooks-42B883)](https://typicode.github.io/husky/)
[![Code Style](https://img.shields.io/badge/code_style-standard-brightgreen.svg)](https://standardjs.com/)

[Documentation](app/docs/) • [Getting Started](app/docs/GETTING_STARTED.md) • [API Docs](app/docs/API_DOCUMENTATION.md) • [Features](app/docs/FEATURES.md)

</div>

---

## What is Howl2Go?

Howl2Go revolutionizes food ordering by **eliminating traditional menus**. Instead of scrolling through endless options, simply describe what you want in plain English:

> *"Meal under 500 calories"*
>
> *"Give me something with low carbs"*
>
> *"Find me low fat burger"*

Our AI instantly understands your requirements and shows you exactly what you're looking for.

## ⚙️ DevOps Pipeline

The application above is the workload. The CSC 519 project is the pipeline that tests, releases, measures and stress-tests it.

- **Report:** [final_report.md](final_report.md), with the earlier [status_report.md](status_report.md)
- **From a feature to production:** [RELEASE.md](app/docs/RELEASE.md)

In short: a feature branch goes into `dev` through a reviewed pull request that must pass lint, tests and static analysis. Pushing a release branch runs those checks again, builds and scans the images, deploys staging and tests it there. Merging the release branch into `main` deploys each changed component to the idle blue/green slot, checks it against the SLOs before and after users are moved to it, and moves them back if it fails.

### Required elements

| Element | Where |
|---------|-------|
| GitHub Actions | [.github/workflows/](.github/workflows) |
| Linting and testing | [backend-ci.yml](.github/workflows/backend-ci.yml), [frontend-ci.yml](.github/workflows/frontend-ci.yml) and [static-analysis.yml](.github/workflows/static-analysis.yml), which [release-branch.yml](.github/workflows/release-branch.yml) also runs before it builds anything |
| Secret management | GitHub Secrets hold what the workflows need, listed in [CI.md](app/docs/CI.md). The playbook creates the application's own keys on the cluster, and reads the Groq key, the Grafana password and the runner's token from an encrypted Ansible Vault file ([Secrets in Ansible Vault](deploy/ansible/README.md#secrets-in-ansible-vault)) |
| Ansible | [deploy/ansible/](deploy/ansible/README.md) |
| Branch protection | `dev` and `main` need a review and passing `backend-test`, `frontend-test` and `semgrep`. Release branches are protected too |
| Release branch trigger | [release-branch.yml](.github/workflows/release-branch.yml) on a push to `release/**`, [production.yml](.github/workflows/production.yml) on a merge into `main` |
| Deployment strategy | Blue/green with automatic rollback: [deploy/production/](deploy/production/README.md), [release.sh](scripts/release/release.sh) |
| Containerized deployment | [backend](app/Howl2Go_backend/Dockerfile) and [frontend](app/Howl2Go_frontend/Dockerfile) images, one per commit, built and scanned by [build-images.sh](scripts/release/build-images.sh) |

### Area of Depth 1: Reproducible Kubernetes Platform and Container Orchestration

One Ansible command turns blank VCL machines into a K3s cluster with staging, production, monitoring and the runner that deploys releases.

| What | Where | How to run or see it |
|------|-------|----------------------|
| Provisioning, repeat runs and measured results | [deploy/ansible/](deploy/ansible/README.md) | [Provision a new reservation](deploy/ansible/README.md#provision-a-new-reservation) |
| Roles: K3s, database, production, monitoring, deploy runner | [deploy/ansible/roles/](deploy/ansible/roles) | Run by `deploy/ansible/site.yml` |
| Staging | [deploy/staging/](deploy/staging/README.md) | `deploy/staging/deploy.sh` |
| Production slots, Services and ingress | [deploy/production/](deploy/production/README.md) | `scripts/release/setup-production.sh` |
| Database on its own host, with nightly backups | [deploy/ansible/roles/mongo/](deploy/ansible/roles/mongo) | Set up by the playbook when the inventory has a `db` host |
| Production lock: one change at a time | [lock.sh](scripts/release/lock.sh) | Taken by the playbook and by every release |
| Local cluster | [deploy/local/k3d-up.sh](deploy/local/k3d-up.sh) | `deploy/local/k3d-up.sh` |

### Area of Depth 2: Observability and SLO-Gated Releases

Service level objectives (SLOs, our targets for errors and speed) decide whether a release is promoted, rejected or rolled back. In ten evaluation runs on VCL, all 4 healthy versions were released and all 6 faulty ones were rejected or rolled back.

| What | Where | How to run or see it |
|------|-------|----------------------|
| Backend metrics and health | [metrics.js](app/Howl2Go_backend/src/config/metrics.js), [health routes](app/Howl2Go_backend/src/routes/health.routes.js) | With the backend running: `/metrics`, `/api/health/live`, `/api/health/ready` |
| Prometheus, Grafana and Alertmanager | [monitoring/](monitoring/README.md) | `monitoring/install.sh` on the cluster; the playbook runs it too |
| SLIs and SLOs | [SLO.md](monitoring/SLO.md), [sli.rules.yaml](monitoring/rules/sli.rules.yaml), [slo-thresholds.conf](monitoring/slo-thresholds.conf) | The release gate reads its limits from `slo-thresholds.conf` |
| Alert rules and their tests | [alerts.rules.yaml](monitoring/rules/alerts.rules.yaml), [rules.test.yaml](monitoring/tests/rules.test.yaml) | `monitoring/test-rules.sh`, which CI runs in [monitoring-rules.yml](.github/workflows/monitoring-rules.yml) |
| Dashboards as code | [service overview](monitoring/dashboards/service-overview.json), [blue/green release](monitoring/dashboards/release-bluegreen.json) | Grafana: [Open the UIs](monitoring/README.md#open-the-uis) |
| SLO gate | [slo-gate.sh](scripts/release/slo-gate.sh) | [Release gate](scripts/release/README.md#release-gate) |
| A whole blue/green release: candidate, test traffic, gate, switch, second check, rollback | [release.sh](scripts/release/release.sh) | [Full release](scripts/release/README.md#full-release); tests with `bash scripts/release/tests/run.sh` |
| Release-branch workflow: checks, image build and scan, staging deploy | [release-branch.yml](.github/workflows/release-branch.yml) | Push a `release/vX.Y.Z` branch, or run **Cut release** in Actions |
| Production workflow | [production.yml](.github/workflows/production.yml), [RELEASE.md](app/docs/RELEASE.md) | Merge the release pull request; see Actions (Production release) and Deployments (production) |
| Test-only fault injection | [fault.middleware.js](app/Howl2Go_backend/src/middleware/fault.middleware.js) | Off unless `FAULT_ERROR_RATE` or `FAULT_LATENCY_MS` is set on a candidate |
| Evaluation results | [docs/evidence/depth2/](docs/evidence/depth2/README.md) | Each run's result files are in `runs/` |
| Screenshots and releases through the workflow | [Screenshots](docs/evidence/depth2/README.md#screenshots), [releases](docs/evidence/depth2/README.md#releases-through-the-workflow) | A healthy release, a rejected candidate and a rollback on the Grafana release dashboard |

### Area of Depth 3: Resilience and Performance Validation

k6 traffic and controlled failures test each release on staging, and larger studies measure capacity and endurance by hand.

| What | Where | How to run or see it |
|------|-------|----------------------|
| Smoke check on staging | [tests/k6/](tests/k6/README.md) | Runs in [release-branch.yml](.github/workflows/release-branch.yml); a failure stops the release |
| Staging SLO check under load | [staging_sli.py](scripts/release/staging_sli.py) | Runs in the same workflow; a failure stops the release |
| Backend pod recovery check | [staging_pod_recovery.py](scripts/release/staging_pod_recovery.py) | Runs in the same workflow; a failure stops the release |
| Performance comparison with the previous release | [RELEASE-REGRESSION.md](scripts/performance/RELEASE-REGRESSION.md) | Runs in the same workflow; reports only |
| Staging dashboards | [release checks](monitoring/dashboards/staging-release-checks.json), [pod recovery](monitoring/dashboards/staging-pod-recovery.json) | Grafana: [Open the UIs](monitoring/README.md#open-the-uis) |
| Repeatable baselines | [RUNBOOK.md](tests/k6/baselines/RUNBOOK.md) | `npm run perf:baseline` |
| Capacity and replica scaling | [CAPACITY.md](app/docs/CAPACITY.md) | By hand; [results](docs/evidence/capacity/2026-11-22-capacity.md) |
| Spike and two-hour endurance | [ENDURANCE.md](app/docs/ENDURANCE.md) | By hand; [results](docs/evidence/endurance/2026-11-22-endurance.md) |
| Failure and recovery evidence | [docs/evidence/](docs/evidence) | [Pod recovery](docs/evidence/staging-checks/2026-11-20-backend-recovery.md), [manual experiments](docs/evidence/manual/README.md) |

## ✨ Key Features

<table>
<tr>
<td width="50%">

### 🧠 **Natural Language Search**
Search using conversational queries instead of complex filters. Powered by Qwen3.8 via Groq.

### 📊 **Smart Nutritional Filtering**
Filter by calories, protein, carbs, fat, fiber, sugar, transfat, and 10+ nutritional parameters.

### 🏪 **Multi-Restaurant Discovery**
Browse 1,148+ items from McDonald's, Burger King, Wendy's, KFC, Taco Bell.

</td>
<td width="50%">

### ⚡ **Lightning Fast**
Get results in under 2 seconds with optimized MongoDB queries and AI processing.

### 🎨 **Beautiful UI**
Modern dark theme with smooth animations and responsive design that works on all devices.

### 🔒 **Developer-Friendly**
Complete REST API, TypeScript support, comprehensive docs, and pre-commit and post-commit hooks.

</td>
</tr>
</table>

## 🚀 Quick Start

### Prerequisites
- Node.js 22.23.5 (`.nvmrc`; `nvm use` picks it up) and npm 10
- MongoDB Atlas account (or local MongoDB)
- Groq API key ([Get free key](https://console.groq.com))

### 1. Clone the Repository
```bash
git clone https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO.git
cd CSC-519-Project-HOWL2GO/app
```

### 2. Setup Backend
```bash
cd Howl2Go_backend
npm install

# Create .env file
echo "GROQ_API_KEY=your_groq_api_key" > .env
echo "MONGODB_URI=your_mongodb_connection_string" >> .env

# Import nutrition data
npm run import:fastfood

# Start server
npm run dev
```

### 3. Setup Frontend
```bash
cd ../Howl2Go_frontend
npm install
npm run dev
```

### 4. Open Application
Navigate to **http://localhost:3000** and start searching!

📖 **[Full Setup Guide →](app/docs/DEVELOPER_SETUP.md)**

## 🎯 How It Works

```mermaid
graph LR
    A[User Query] --> B[Groq LLM]
    B --> C[Parse Criteria]
    C --> D[MongoDB Query]
    D --> E[Smart Sorting]
    E --> F[Results Display]
```

1. **User enters query** in natural language
2. **AI processes** and extracts nutritional criteria
3. **MongoDB searches** 1,148+ food items
4. **Smart sorting** ranks results by relevance
5. **Beautiful UI** displays matches instantly

## 📸 Screenshots

| Home Page | Search Results |
|-----------|----------------|
| <img src="app/docs/screenshots/home.png" width="400" alt="Home Page"/> | <img src="app/docs/screenshots/results.png" width="400" alt="Search Results"/> |

## 🛠️ Tech Stack

**Frontend**
- Next.js 16 with App Router
- React 19 with TypeScript
- Tailwind CSS 4
- Framer Motion for animations
- Lucide React icons

**Backend**
- Node.js 22 with Express.js 5
- MongoDB Atlas with Mongoose
- Groq SDK (Qwen3.8 27B)
- CORS, Morgan, dotenv

**DevOps**
- Husky for Git hooks
- ESLint for code quality
- Jest for testing
- Nodemon for hot reload

## 📚 Documentation

| Document | Description |
|----------|-------------|
| [Getting Started](app/docs/GETTING_STARTED.md) | Complete user guide with search examples |
| [Developer Setup](app/docs/DEVELOPER_SETUP.md) | Development environment setup |
| [Continuous Integration](app/docs/CI.md) | Branch triggers, quality gates, runner requirements, and local checks |
| [Releasing to production](app/docs/RELEASE.md) | From a release branch to production, the release workflow, and going back |
| [k6 Smoke Tests](tests/k6/README.md) | Configurable frontend/backend smoke checks and release-gate interface |
| [API Documentation](app/docs/API_DOCUMENTATION.md) | REST API reference |
| [Features](app/docs/FEATURES.md) | Complete feature catalog |
| [VCL staging](deploy/ansible/README.md) | Ansible provisioning, repeat runs and validation |

## 🧪 Testing

```bash
# Backend tests
cd app/Howl2Go_backend
npm test

# Frontend tests, from the repository root
cd app/Howl2Go_frontend
npm test
```

**Test Coverage:**
- 200+ comprehensive test cases for Frontend and Backend Functionalities respectively
- Unit tests for API endpoints
- Integration tests for LLM service
- Frontend component tests

## 🗂️ Project Structure

```
CSC-519-Project-HOWL2GO/
├── .github/workflows/        # CI, release-branch and production workflows
├── app/
│   ├── Howl2Go_backend/      # Express.js API server
│   ├── Howl2Go_frontend/     # Next.js React app
│   ├── data/fast-food/       # Nutrition CSV for npm run import:fastfood
│   └── docs/                 # Project documentation
├── deploy/                   # Ansible, staging, production and local k3d
├── docs/evidence/            # Measured results
├── monitoring/               # Prometheus, Grafana, alerts and SLOs
├── scripts/                  # Release, performance and resilience scripts
├── tests/k6/                 # Smoke, staging and baseline tests
├── final_report.md           # Final report
└── README.md                 # This file
```

## 🌟 Feature Highlights

### Current Milestones
- ✅ Natural language food search
- ✅ Multi-restaurant discovery (1,148+ items)
- ✅ Nutritional filtering (10+ parameters)
- ✅ Smart recommendations
- ✅ Shopping cart with place order
- ✅ Beautiful dark theme UI
- ✅ Responsive design
- ✅ User authentication

### Future Milestones
- Ingredient-Based Recommendations
- Order History Insights
- Price-Based Recommendations
- Fine-Tuned LLM Integration
- Group Orders Optimization
- Smart Reordering Suggestions

**[Full Roadmap →](app/docs/FEATURES.md)**

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🤝 Contributing

We welcome contributions! Please see our [Contributing Guide](CONTRIBUTING.md) for details.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

## 🙏 Acknowledgments

- **Groq** for LLM API access
- **MongoDB** for database hosting
- **Next.js Team** for the amazing framework
- **Open Source Community** for inspiration and tools