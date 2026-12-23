import React from "react";
import History from "./History";
import PersonalHistory from "./PersonalHistory";
import { useSession } from "../hooks/useSession";

// Muc "Lich su" theo vai tro (chot 21/12/2026):
//  - Admin: lich su sac TOAN BAI (Cloud Hub tu ghi moi phien, moi o).
//  - User : chi cac phien user TU XAC NHAN o (bam "Luu phien sac vao tai khoan" / "Tiep tuc sac" tai Bai do).
export default function HistoryByRole() {
  const session = useSession();
  if (session?.profile?.role === "admin")
    return (
      <section className="page-view">
        <div className="wrap mvc-content">
          <History kind="sessions" title="Lịch sử sạc toàn bãi" />
        </div>
      </section>
    );
  return <PersonalHistory />;
}
