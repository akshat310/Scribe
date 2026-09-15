import { Link, Route, Routes } from "react-router-dom";
import DocumentPage from "./pages/DocumentPage";
import HomePage from "./pages/HomePage";

export default function App() {
  return (
    <div className="min-h-screen flex flex-col">
      <header className="bg-white border-b border-ink-200">
        <div className="max-w-7xl mx-auto px-4 h-14 flex items-center justify-between">
          <Link to="/" className="flex items-center gap-2">
            <span className="w-8 h-8 rounded-lg bg-ink-800 text-white grid place-items-center font-bold">S</span>
            <span className="font-semibold text-ink-900 text-lg">Scribe</span>
            <span className="hidden sm:inline text-sm text-slate-500 ml-2">handwritten records → data</span>
          </Link>
          <Link to="/" className="text-sm text-ink-700 hover:underline">My documents</Link>
        </div>
      </header>
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 py-6">
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/d/:id" element={<DocumentPage />} />
        </Routes>
      </main>
    </div>
  );
}
