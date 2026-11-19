package openrouter

import (
	"encoding/json"
	"mcpbench/internal/ollama"
)

func toolCall(id, name, args string) ollama.ToolCall {
	return ollama.ToolCall{ID: id, Function: ollama.Function{Name: name, Arguments: json.RawMessage(args)}}
}
