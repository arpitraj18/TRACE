import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import Overview from "./pages/Overview";
import Services from "./pages/Services";
import ServiceDetail from "./pages/ServiceDetail";
import Incidents from "./pages/Incidents";
import IncidentDetail from "./pages/IncidentDetail";
import Telemetry from "./pages/Telemetry";
import RootCause from "./pages/RootCause";
import Investigations from "./pages/Investigations";
import Evaluation from "./pages/Evaluation";
import Simulator from "./pages/Simulator";
import Documentation from "./pages/Documentation";
import SettingsPage from "./pages/Settings";
import NotFound from "./pages/NotFound";

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Overview />} />
        <Route path="/services" element={<Services />} />
        <Route path="/services/:name" element={<ServiceDetail />} />
        <Route path="/incidents" element={<Incidents />} />
        <Route path="/incidents/:id" element={<IncidentDetail />} />
        <Route path="/telemetry" element={<Telemetry />} />
        <Route path="/root-cause" element={<RootCause />} />
        <Route path="/investigations" element={<Investigations />} />
        <Route path="/evaluation" element={<Evaluation />} />
        <Route path="/simulator" element={<Simulator />} />
        <Route path="/docs" element={<Documentation />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Layout>
  );
}
