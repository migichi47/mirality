import {
  BookOpen,
  Bot,
  Boxes,
  BrainCircuit,
  Camera,
  Database,
  LayoutDashboard,
  Network,
  Settings,
  SlidersHorizontal,
  Smartphone,
  Sparkles,
  type LucideIcon,
} from "lucide-react";

export type NavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  description: string;
};

export const NAV_ITEMS: NavItem[] = [
  {
    label: "Dashboard",
    href: "/dashboard",
    icon: LayoutDashboard,
    description:
      "Fleet overview, robot status, and system health at a glance.",
  },
  {
    label: "Control Robot",
    href: "/control-robot",
    icon: Bot,
    description:
      "Direct teleoperation and manual control interfaces for connected robots.",
  },
  {
    label: "Leader Devices",
    href: "/leader-devices",
    icon: Smartphone,
    description:
      "Pair phones and manage leader devices that command the robot.",
  },
  {
    label: "Simulation",
    href: "/simulation",
    icon: Boxes,
    description:
      "MuJoCo physics simulation of the OpenArm 2.0 with a live 3D viewport.",
  },
  {
    label: "Browse Datasets",
    href: "/datasets",
    icon: Database,
    description:
      "Explore, manage, and export recorded robotics datasets and episodes.",
  },
  {
    label: "Calibration",
    href: "/calibration",
    icon: SlidersHorizontal,
    description:
      "Calibrate joints, cameras, and sensors to keep robots accurate.",
  },
  {
    label: "AI Training",
    href: "/ai-training",
    icon: BrainCircuit,
    description:
      "Launch and monitor training runs on your robotics datasets.",
  },
  {
    label: "AI Control",
    href: "/ai-control",
    icon: Sparkles,
    description:
      "Deploy trained policies and let AI drive robot behavior.",
  },
  {
    label: "Admin Configuration",
    href: "/admin-configuration",
    icon: Settings,
    description:
      "Platform settings, users, permissions, and environment configuration.",
  },
  {
    label: "API Documentation",
    href: "/api-documentation",
    icon: BookOpen,
    description:
      "Reference documentation for the Mirality API and integrations.",
  },
  {
    label: "Camera Overview",
    href: "/camera-overview",
    icon: Camera,
    description:
      "Live feeds and management for robot-mounted and workspace cameras.",
  },
  {
    label: "Network Management",
    href: "/network-management",
    icon: Network,
    description:
      "Configure network interfaces, connectivity, and robot discovery.",
  },
];

export const DEFAULT_ROUTE = "/dashboard";

export function getNavItem(href: string): NavItem | undefined {
  return NAV_ITEMS.find((item) => item.href === href);
}
