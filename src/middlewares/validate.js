export function validate(schema, target = "body") {
  return (req, res, next) => {
    const { error, value } = schema.required().validate(req[target], {
      abortEarly: false,
      convert: target === "query",
      allowUnknown: false,
    });
    if (error)
      return res.status(400).json({
        error: "Dữ liệu không hợp lệ",
        details: error.details.map((d) => ({
          field: d.path.join("."),
          message: d.message,
        })),
      });
    req.validated = { ...req.validated, [target]: value };
    if (target === "body") req.body = value;
    next();
  };
}
