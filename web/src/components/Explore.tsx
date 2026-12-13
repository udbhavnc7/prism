import { useState } from "react";

import Anomalies from "./Anomalies";
import Clusters from "./Clusters";
import Joins from "./Joins";
import Scenarios from "./Scenarios";
import type { DatasetSummary, DatasetVersion } from "../types";

type Sub = "anomalies" | "clusters" | "scenarios" | "joins";

const TABS: { value: Sub; label: string }[] = [
  { value: "anomalies", label: "Anomalies" },
  { value: "clusters", label: "Clusters" },
  { value: "scenarios", label: "What-if" },
  { value: "joins", label: "Joins" },
];

interface Props {
  version: DatasetVersion | null;
  datasets: DatasetSummary[];
}

export default function Explore({ version, datasets }: Props) {
  const [sub, setSub] = useState<Sub>("anomalies");

  return (
    <>
      <nav className="subtabs" aria-label="Explore modes">
        {TABS.map((tab) => (
          <button
            key={tab.value}
            className={sub === tab.value ? "subtab subtab--active" : "subtab"}
            onClick={() => setSub(tab.value)}
          >
            {tab.label}
          </button>
        ))}
      </nav>
      {sub === "anomalies" ? (
        <Anomalies version={version} />
      ) : sub === "clusters" ? (
        <Clusters version={version} />
      ) : sub === "scenarios" ? (
        <Scenarios version={version} />
      ) : (
        <Joins version={version} datasets={datasets} />
      )}
    </>
  );
}
