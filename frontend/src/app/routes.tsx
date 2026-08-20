import { Route, Routes } from "react-router-dom";
import { HomePage } from "@/pages/HomePage";
import { SignalDetailPage } from "@/pages/SignalDetailPage";
import { DemoPage } from "@/pages/DemoPage";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/signals/:id" element={<SignalDetailPage />} />
      <Route path="/demo" element={<DemoPage />} />
      <Route path="*" element={<HomePage />} />
    </Routes>
  );
}
