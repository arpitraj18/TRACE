import { Link } from "react-router-dom";
import { Empty } from "../components/ui";

export default function NotFound() {
  return <div className="box"><Empty title="Page not found"><p>This page does not exist.</p><Link to="/" className="btn">Go to overview</Link></Empty></div>;
}
