const errors = {
  user_already_exists: [
    409,
    "ACCOUNT_EXISTS",
    "Tên đăng nhập (hoặc email) này đã có người dùng. Hãy chọn tên khác, hoặc đăng nhập nếu đó là tài khoản của bạn.",
  ],
  email_exists: [
    409,
    "ACCOUNT_EXISTS",
    "Tên đăng nhập (hoặc email) này đã có người dùng. Hãy chọn tên khác, hoặc đăng nhập nếu đó là tài khoản của bạn.",
  ],
  email_not_confirmed: [
    403,
    "EMAIL_NOT_CONFIRMED",
    "Tài khoản chưa xác nhận email. Kiểm tra hộp thư và thư rác trước khi đăng nhập.",
  ],
  signup_disabled: [
    403,
    "SIGNUP_DISABLED",
    "Supabase đang tắt đăng ký tài khoản mới. Quản trị viên cần bật lại chức năng đăng ký.",
  ],
  email_provider_disabled: [
    403,
    "EMAIL_PROVIDER_DISABLED",
    "Phương thức đăng nhập bằng mật khẩu đang bị tắt trong Supabase.",
  ],
  over_email_send_rate_limit: [
    429,
    "EMAIL_RATE_LIMIT",
    "Đã vượt giới hạn gửi email xác nhận. Vui lòng đợi rồi thử lại hoặc đăng nhập nếu đã có tài khoản.",
  ],
  over_request_rate_limit: [
    429,
    "AUTH_RATE_LIMIT",
    "Có quá nhiều yêu cầu xác thực. Vui lòng đợi rồi thử lại.",
  ],
  weak_password: [
    400,
    "WEAK_PASSWORD",
    "Mật khẩu chưa đáp ứng yêu cầu bảo mật của Supabase. Hãy chọn mật khẩu mạnh hơn.",
  ],
  email_address_invalid: [
    400,
    "INVALID_EMAIL",
    "Supabase không chấp nhận địa chỉ email này. Vui lòng kiểm tra lại.",
  ],
  email_address_not_authorized: [
    400,
    "EMAIL_NOT_AUTHORIZED",
    "Dịch vụ email của Supabase chưa cho phép gửi xác nhận tới địa chỉ này. Quản trị viên cần kiểm tra cấu hình gửi email.",
  ],
  invalid_credentials: [
    401,
    "INVALID_CREDENTIALS",
    "Thông tin đăng nhập không hợp lệ.",
  ],
};
export function authFailure(error, operation = "signup") {
  let result = errors[error?.code];
  if (!result && /database error/i.test(error?.message || ""))
    result = [
      502,
      "AUTH_DATABASE_ERROR",
      "Supabase không lưu được tài khoản. Quản trị viên cần kiểm tra bảng user_profiles và trigger tạo hồ sơ trong database.",
    ];
  if (!result && error?.status === 429)
    result = [
      429,
      "AUTH_RATE_LIMIT",
      "Dịch vụ xác thực đang giới hạn yêu cầu. Vui lòng đợi rồi thử lại.",
    ];
  if (!result && [401, 403].includes(error?.status))
    result = [
      503,
      "AUTH_PROVIDER_CONFIG",
      "Kết nối Supabase bị từ chối. Kiểm tra SUPABASE_URL và SUPABASE_KEY trong .env.",
    ];
  if (!result && (!error?.status || error.status >= 500))
    result = [
      503,
      "AUTH_PROVIDER_UNAVAILABLE",
      "Dịch vụ xác thực chưa sẵn sàng. Kiểm tra kết nối Supabase rồi thử lại.",
    ];
  result ||=
    operation === "login"
      ? [401, "INVALID_CREDENTIALS", "Thông tin đăng nhập không hợp lệ."]
      : [
          400,
          "SIGNUP_FAILED",
          "Không hoàn tất được đăng ký. Hãy thử đăng nhập nếu đã đăng ký trước đó, hoặc liên hệ quản trị viên.",
        ];
  const [status, code, message] = result;
  return { status, code, message };
}
