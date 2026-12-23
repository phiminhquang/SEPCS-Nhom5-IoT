import React from "react";
export default function Bound({ as: Tag, bindings, children, ...props }) {
  const override = bindings[props.id] || {};
  if (override.element !== undefined) return override.element;
  const { children: content = children, element, ...rest } = override;
  return (
    <Tag {...props} {...rest}>
      {content}
    </Tag>
  );
}
