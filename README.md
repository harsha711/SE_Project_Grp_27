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
cd Howl2Go_backend
npm test

# Frontend tests
cd Howl2Go_frontend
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
├── .github/workflows/        # Backend and frontend CI
├── app/
│   ├── Howl2Go_backend/      # Express.js API server
│   ├── Howl2Go_frontend/     # Next.js React app
│   ├── data/fast-food/       # Nutrition CSV for npm run import:fastfood
│   └── docs/                 # Project documentation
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
- **MongoDB Atlas** for database hosting
- **Next.js Team** for the amazing framework
- **Open Source Community** for inspiration and tools

## 📞 Support

- 📧 Email: supp0rt.howl2go@gmail.com
- 🐛 Issues: [GitHub Issues](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues)
- 💬 Discussions: [GitHub Discussions](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/discussions)

---

<div align="center">

**Made with ❤️ by the Howl2Go team**

*Crave it. Find it. Instantly.*

</div>
