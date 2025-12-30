"""
DeepSeek models through LiteLLM.

deepseek-reasoner
"""

import os
import sys
import time
from typing import Literal

import litellm
from litellm import completion_cost
from litellm.exceptions import BadRequestError as LiteLLMBadRequestError
from litellm.utils import Choices, Message, ModelResponse

from app.log import log_and_cprint, log_and_print
from app.model import common
from app.model.common import Model, ModelNoResponseError, Usage


class DeepSeekModel(Model):
    """
    Base class for DeepSeek models through LiteLLM.
    """
    
    _instances = {}

    def __new__(cls):
        if cls not in cls._instances:
            cls._instances[cls] = super().__new__(cls)
            cls._instances[cls]._initialized = False
        return cls._instances[cls]

    def __init__(
        self,
        name: str,
        cost_per_input: float,
        cost_per_output: float,
        max_output_token: int = 4096,
        parallel_tool_call: bool = False,
    ):
        if self._initialized:
            return
        
        super().__init__(name, cost_per_input, cost_per_output, parallel_tool_call)
        self.name = name
        self.max_output_token = max_output_token
        self._initialized = True

    def setup(self) -> None:
        """
        Check API key.
        """
        self.check_api_key()

    def check_api_key(self) -> str:
        key_name = "DEEPSEEK_API_KEY"
        key = os.getenv(key_name)
        if not key:
            print(f"Please set the {key_name} env var")
            sys.exit(1)
        return key

    def extract_resp_content(self, chat_message: Message) -> str:
        """
        Given a chat completion message, extract the content from it.
        """
        content = chat_message.content
        if content is None:
            return ""
        else:
            return content

    def _perform_call(
        self,
        messages: list[dict],
        top_p=1,
        tools=None,
        response_format: Literal["text", "json_object"] = "text",
        temperature: float | None = None,
        **kwargs,
    ):
        if temperature is None:
            temperature = common.MODEL_TEMP

        try:
            start_time = time.time()
            
            # DeepSeek models don't support prefill like GPT, so handle JSON format differently
            if response_format == "json_object":
                # Add instruction for JSON response
                last_content = messages[-1]["content"]
                last_content += "\nPlease respond with a valid JSON object only, starting with { and ending with }."
                messages[-1]["content"] = last_content

            response = litellm.completion(
                model=self.name,
                messages=messages,
                temperature=temperature,
                max_tokens=self.max_output_token,
                top_p=top_p,
                stream=False,
                tools=tools, 
                api_base="https://api.deepseek.com/",
                api_key= self.check_api_key(),
                **kwargs, 
            )
            
            latency = time.time() - start_time

            assert isinstance(response, ModelResponse)

            # Check if the response has valid choices before proceeding
            if not response.choices or len(response.choices) == 0:
                raise ModelNoResponseError(
                    f"Model {self.name} returned a response with no choices. Response: {response}"
                )

            resp_usage = response.usage
            assert resp_usage is not None

            input_tokens = int(resp_usage.prompt_tokens)
            output_tokens = int(resp_usage.completion_tokens)
            
            # Calculate cost using litellm's cost calculation
            cost = completion_cost(model=self.name, completion_response=response)

            # Extract cache tokens if available
            cache_creation_tokens = int(
                resp_usage.get("cache_creation_input_tokens", 0)
            )
            cache_read_tokens = int(resp_usage.get("cache_read_input_tokens", 0))

            first_resp_choice = response.choices[0]
            assert isinstance(first_resp_choice, Choices)
            resp_msg: Message = first_resp_choice.message

            # Extract content from the message       
            content = [response.choices[0].message.content, response.choices[0].message.reasoning_content]

            # Extract tool calls from the message
            tool_calls = (
                resp_msg.tool_calls if hasattr(resp_msg, "tool_calls") else None
            )

            log_and_cprint(
                f"Model ({self.name}) API request usage info: "
                f"{{input_tokens={input_tokens}, output_tokens={output_tokens}, cache_read_tokens={cache_read_tokens}, cache_write_tokens={cache_creation_tokens}}}, cost={cost:.6f} USD, latency={latency:.6f} seconds",
                style="yellow",
            )

            # Return content, tool_calls, and stats
            return (
                content,
                tool_calls,
                Usage(
                    model=self.name,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cache_read_tokens=cache_read_tokens,
                    cache_write_tokens=cache_creation_tokens,
                    cost=cost,
                    latency=latency,
                    call_cnt=1,
                ),
            )

        except LiteLLMBadRequestError as e:
            if hasattr(e, 'code') and e.code == "context_length_exceeded":
                log_and_print("Context length exceeded")
            raise e

# DeepSeek specific model classes
class DeepSeekChat(DeepSeekModel):
    def __init__(self):
        # DeepSeek Chat pricing: $0.14 per 1M input tokens, $0.28 per 1M output tokens
        super().__init__(
            "deepseek/deepseek-chat",  # LiteLLM model name
            0.00000014,      # $0.14 per 1M tokens = $0.00000014 per token
            0.00000028,      # $0.28 per 1M tokens = $0.00000028 per token
            max_output_token=4096,
            parallel_tool_call=True
        )
        self.note = "DeepSeek Chat model (supports 128K context)"


class DeepSeekV3(DeepSeekModel):
    def __init__(self):
        # DeepSeek V3 pricing: $0.14 per 1M input tokens, $0.28 per 1M output tokens
        super().__init__(
            "deepseek/deepseek-v3",  # LiteLLM model name
            0.00000014,     # $0.14 per 1M tokens = $0.00000014 per token
            0.00000028,     # $0.28 per 1M tokens = $0.00000028 per token
            max_output_token=4096,
            parallel_tool_call=True
        )
        self.note = "DeepSeek V3 model (latest version)"

# 新增 DeepSeek 模型类
class DeepSeekReasoner(DeepSeekModel):
    def __init__(self):
        # DeepSeek Reasoner 定价：$0.18 per 1M input tokens, $0.36 per 1M output tokens
        # 推理专项模型，优化数学/逻辑推理，官方标准模型名：deepseek-reasoner
        super().__init__(
            "deepseek/deepseek-reasoner",  
            0.00000018,      # $0.18 per 1M tokens = $0.00000018 per token
            0.00000036,      # $0.36 per 1M tokens = $0.00000036 per token
            max_output_token=16384,     # 超大输出上限适配长推理链
            parallel_tool_call=True
        )

class DeepSeekV3_2Speciale(DeepSeekModel):
    def __init__(self):
        # DeepSeek V3.2-Speciale 定价：$0.20 per 1M input tokens, $0.40 per 1M output tokens
        # 极致推理特化版，数学/编程竞赛级能力
        super().__init__(
            "deepseek/v3.2_speciale_expires_on_20251215",  # LiteLLM model name
            0.00000020,      # $0.20 per 1M tokens = $0.00000020 per token
            0.00000040,      # $0.40 per 1M tokens = $0.00000040 per token
            max_output_token=16384,    # 超大输出上限适配长推理链
            parallel_tool_call=True
        )
        self.note = "DeepSeek V3.2-Speciale model (ultimate reasoning, math/IOI/ICPC competition level, 128K context)"






