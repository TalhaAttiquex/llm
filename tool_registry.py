"""Registry for validated, allowlisted desktop tools."""


class ToolRegistryError(Exception):
    """Raised when a tool request is unknown or has invalid arguments."""


class ToolRegistry:
    def __init__(self):
        self._tools = {}

    def register(self, name, description, parameters, handler):
        if not isinstance(name, str) or not name or name in self._tools:
            raise ValueError("Tool names must be non-empty and unique.")
        if parameters.get("type") != "object":
            raise ValueError("Tool parameters must use an object schema.")
        self._tools[name] = {
            "description": description,
            "parameters": parameters,
            "handler": handler,
        }

    def schemas(self):
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool["description"],
                    "parameters": tool["parameters"],
                },
            }
            for name, tool in self._tools.items()
        ]

    def execute(self, name, arguments):
        if not isinstance(name, str):
            raise ToolRegistryError("Tool name must be text.")
        tool = self._tools.get(name)
        if tool is None:
            raise ToolRegistryError("Unknown desktop tool: {}".format(name))
        if not isinstance(arguments, dict):
            raise ToolRegistryError("Tool arguments must be a JSON object.")

        schema = tool["parameters"]
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        missing = [key for key in required if key not in arguments]
        extra = [key for key in arguments if key not in properties]
        if missing:
            raise ToolRegistryError(
                "Missing required tool arguments: {}.".format(", ".join(missing))
            )
        if extra and schema.get("additionalProperties") is False:
            raise ToolRegistryError(
                "Unsupported tool arguments: {}.".format(", ".join(extra))
            )

        for key, value in arguments.items():
            definition = properties.get(key)
            if definition is None:
                continue
            value_type = definition.get("type")
            type_validators = {
                "string": lambda item: isinstance(item, str),
                "integer": lambda item: isinstance(item, int)
                and not isinstance(item, bool),
                "number": lambda item: isinstance(item, (int, float))
                and not isinstance(item, bool),
                "boolean": lambda item: isinstance(item, bool),
                "object": lambda item: isinstance(item, dict),
                "array": lambda item: isinstance(item, list),
            }
            validator = type_validators.get(value_type)
            if validator is not None and not validator(value):
                raise ToolRegistryError(
                    "Tool argument {!r} must be {}.".format(key, value_type)
                )
            if value_type == "string" and not value.strip():
                raise ToolRegistryError(
                    "Tool argument {!r} must be a non-empty string.".format(key)
                )
            minimum_length = definition.get("minLength")
            maximum_length = definition.get("maxLength")
            if minimum_length is not None and len(value) < minimum_length:
                raise ToolRegistryError(
                    "Tool argument {!r} must contain at least {} characters."
                    .format(key, minimum_length)
                )
            if maximum_length is not None and len(value) > maximum_length:
                raise ToolRegistryError(
                    "Tool argument {!r} must contain at most {} characters."
                    .format(key, maximum_length)
                )
            allowed = definition.get("enum")
            if allowed is not None and value not in allowed:
                raise ToolRegistryError(
                    "Tool argument {!r} is not an allowed value.".format(key)
                )
            minimum = definition.get("minimum")
            maximum = definition.get("maximum")
            if minimum is not None and value < minimum:
                raise ToolRegistryError(
                    "Tool argument {!r} must be at least {}.".format(
                        key, minimum
                    )
                )
            if maximum is not None and value > maximum:
                raise ToolRegistryError(
                    "Tool argument {!r} must be at most {}.".format(
                        key, maximum
                    )
                )

        return tool["handler"](**arguments)
