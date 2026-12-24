function escapeHtml(value: string) {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function message(
  subject: string,
  intro: string,
  highlight: string,
  footer: string,
  declined = false,
  otp = false,
) {
  const accent = declined ? "#9a4529" : "#086454";
  const tint = declined ? "#fff3eb" : "#e8f6f1";
  const htmlContent = `<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <body style="margin:0;background:#eef3f2;font-family:Arial,sans-serif;color:#19332f">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:28px 12px">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:540px;background:#fff;border:1px solid #d5e3df;border-radius:16px;overflow:hidden">
  <tr><td bgcolor="#10483e" style="padding:22px 28px;color:white;font-size:22px;font-weight:bold;background:linear-gradient(110deg,#10483e,#176d5d)">Defect</td></tr>
  <tr><td style="padding:26px"><h1 style="margin:0 0 18px;font-size:23px;line-height:1.3">${escapeHtml(subject)}</h1>
  <p style="line-height:1.6">${escapeHtml(intro)}</p>
  <p style="padding:16px;border-left:4px solid ${accent};border-radius:8px;background:${tint};color:${accent};overflow-wrap:anywhere;font-weight:bold;${otp ? "font-family:monospace;font-size:32px;letter-spacing:5px;" : "font-size:17px;line-height:1.5;"}">${escapeHtml(highlight)}</p>
  <p style="line-height:1.6;color:#415851">${escapeHtml(footer)}</p></td></tr>
  </table></td></tr></table></body></html>`;
  return {
    subject,
    textContent: [subject, intro, highlight, footer].join("\n\n"),
    htmlContent,
  };
}

export function otpMail(purpose: string, code: string) {
  const title = purpose === "reset" ? "Đặt lại mật khẩu" : "Xác minh email";
  return message(
    title,
    "Nhập mã sau trong ứng dụng Defect. Mã có hiệu lực trong 5 phút.",
    code,
    "Giữ bí mật mã này. Nếu bạn không yêu cầu mã, hãy bỏ qua email.",
    false,
    true,
  );
}

export function decisionMail(id: string, name: string, approved: boolean, reason: string) {
  const label = approved ? "Đơn đăng ký đã được duyệt" : "Đơn đăng ký đã bị từ chối";
  const subject = `${label} — ${name.replace(/\s+/g, " ")} [${id.slice(0, 8).toUpperCase()}]`;
  return approved
    ? message(
        subject,
        "Bạn đã được cấp quyền chủ cửa hàng tại Defect.",
        name,
        "Đăng nhập bằng email này để quản lý cửa hàng.",
      )
    : message(
        subject,
        "Quản trị viên đã xem xét đơn đăng ký cửa hàng " + name + ".",
        reason,
        "Bạn có thể đăng nhập, cập nhật thông tin và gửi đơn mới.",
      );
}
