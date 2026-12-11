import { DEFAULT_ROUTE } from "@/lib/navigation";
import { redirect } from "next/navigation";

export default function Home() {
  redirect(DEFAULT_ROUTE);
}
