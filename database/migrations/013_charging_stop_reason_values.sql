-- 013 (21/12/2026): Ly do ket thuc phien sac chi tiet tu ESP32 (truong "stop" / "stopReason").
-- KHONG doi cau truc bang: cot stop_reason da la TEXT, khong co CHECK -> Hub ghi duoc gia tri moi ngay.
-- File nay chi ghi chu cac gia tri hop le de nguoi doc database biet. Chay lai nhieu lan khong sao.
--   FULL              : sac toi moc (Camera hien CHARGED)
--   MANUAL            : nguoi dung / admin bam Dung sac (DISCHARGED)
--   CABLE_UNPLUGGED   : rut sung sac dot ngot (DISCHARGED)
--   RELAY_TRIP        : su co relay tong D22 / ngat nguon (DISCHARGED)
--   SAFETY_TRIP       : ngat an toan P0 PCCC
--   VEHICLE_DEPARTED  : xe roi o
-- Luu y: phien ghi TRUOC 21/12/2026 co MANUAL = gop chung "day / rut sung / dung tay".
BEGIN;
COMMENT ON COLUMN public.charging_sessions.stop_reason IS
  'FULL | MANUAL | CABLE_UNPLUGGED | RELAY_TRIP | SAFETY_TRIP | VEHICLE_DEPARTED (truoc 21/12/2026: MANUAL gop chung day/rut sung/dung tay)';
COMMIT;
