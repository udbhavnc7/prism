import { useState } from "react";

import Anomalies from "./Anomalies";
import Clusters from "./Clusters";
import Joins from "./Joins";
import Scenarios from "./Scenarios";
import { SmoothTabs } from "./ui-kit/KokonutUI";
import type { DatasetSummary, DatasetVersion } from "../types";

type Sub = "anomalies" | "clusters" | "scenarios" | "joins";

const TABS: { id: Sub; label: string }[] = [
  { id: "anomalies", label: "Anomalies" },
  { id: "clusters", label: "Clusters" },
  { id: "scenarios", label: "What-if" },
  { id: "joins", label: "Joins" },
];

interface Props {
  version: DatasetVersion | null;
  datasets: DatasetSummary[];
}

export default function Explore({ version, datasets }: Props) {
  const [sub, setSub] = useState<Sub>("anomalies");

  return (
    <>
      <div>
        <SmoothTabs
          ariaLabel="Explore modes"
          value={sub}
          onChange={(id) => setSub(id as Sub)}
          items={TABS}
        />
      </div>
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
