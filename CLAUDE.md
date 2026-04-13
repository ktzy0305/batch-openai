# OpenAI Batch Request Helper

## Inspiration

The inspiration comes from the need to efficiently manage API costs of repetitive requests to OpenAI's API such as synthetic data generation which can be expensive if not done in batches. The helper provides a structured way to define OpenAI Batch Requests, providing methods to first define individual request bodies, then adding the necessary `custom_id` attribute for unique identification of each request, and finally batching them together for efficient API calls.


## Process

1. **Define Request Body**: The user provides a common message list format for all requests, which serves as the base for each individual request.

    ```
    [
        {
            "role": "system",
            "content": "You are a helpful assistant that generates synthetic data for testing purposes."
        },
        {
            "role": "user",
            "content": "Generate a synthetic user profile with name, age, and email."
        }
    ]
    ```

2. **Add Custom ID**: The helper adds a `custom_id` attribute to each request body, which is essential for tracking and managing individual requests within a batch.

3. **Batch Requests**: The helper provides a method to batch multiple requests together, allowing for efficient API calls and cost management. Each batch becomes a JSONL file that can be sent to OpenAI's API in a single request, reducing overhead and improving performance.

    ```
    {"custom_id": "request_1", "method": "POST", "url": "/v1/chat/completions", "messages": [...]}
    {"custom_id": "request_2", "method": "POST", "url": "/v1/chat/completions", "messages": [...]}
    {"custom_id": "request_3", "method": "POST", "url": "/v1/chat/completions", "messages": [...]}
    ...
    {"custom_id": "request_100", "method": "POST", "url": "/v1/chat/completions", "messages": [...]}
    ```

4. **Upload to OpenAI**: The generated JSONL file is then uploaded using the files endpoint of OpenAI's API, specifying the purpose as "batch". This allows OpenAI to process the batch of requests efficiently. The batch request helper should keep track of the file ID returned from this upload step, as it will be needed for the next step when creating the batch request.

    ```python
    from openai import OpenAI
    client = OpenAI()

    batch_input_file = client.files.create(
        file=open("./data/batch_test/persona_requests.jsonl", "rb"),
        purpose="batch"
    )
    ```

5. **Create Batch Request**: After uploading the batch file, a batch request is created using the batch ID obtained from the upload step. This initiates the processing of the batch of requests by OpenAI's API.

    ```python
    from openai import OpenAI
    client = OpenAI()

    batch_input_file_id = batch_input_file.id
    client.batches.create(
        input_file_id=batch_input_file_id,
        endpoint="/v1/chat/completions",
        completion_window="24h",
        metadata={
            "description": "nightly eval job"
        }
    )
    ```

    This will return a batch object with metadata about the batch request, including its status and results once processing is complete. The helper should keep track of the `id` attribute of the batch object for future reference and management of the batch request.

6. **Monitor Batch Request**: The helper should provide functionality to monitor the status of the batch request, allowing users to check if the batch is still processing, completed, or if there were any errors.

    ```python
    from openai import OpenAI
    client = OpenAI()

    batch_id = "batch_12345"

    batch = client.batches.retrieve("batch_abc123")
    print(batch)
    ```

7. **Handle Batch Results**: Once the batch is complete, you can download the output by making a request against the Files API via the output_file_id field from the Batch object and writing it to a file on your machine, in this case batch_output.jsonl

    ```python
    from openai import OpenAI
    client = OpenAI()

    file_response = client.files.content("file-xyz123")
    print(file_response.text)
    ```

    A potential extension is that we can parse the JSONL output and convert it into structured Pydantic models for easier handling and analysis of the results.

    ```python
    batch = client.batches.retrieve("batch_6794a1cb91e08190a2f95b1744fd28c3")
    # print(batch)
    
    file_response = client.files.content("file-5rgh7nf6EQ1HEdCHNWWkNL")
    
    print(file_response)
    
    jsonl_objects = []
    for line in file_response.text.strip().splitlines():
        try:
            json_obj = json.loads(line)  # Parse the JSON object
            jsonl_objects.append(json_obj)
        except json.JSONDecodeError as e:
            print(f"Error decoding JSON line: {line}")
            print(e)

    personas = []
    for request_obj in jsonl_objects:
        persona = Persona.model_validate_json(
            request_obj["response"]["body"]["choices"][0]["message"]["content"]
        )
        personas.append(persona.model_dump())
        # print(persona)
        # json.loads(request_obj["body"]["choices"][0]["message"]["content"])

    save_as_jsonl(personas, "./data/batch_test/personas.jsonl")
    ```

## Implementation Thoughts

- I am deliberating whether this helper should be implemented as a Service or just a collection of utility functions that handle the steps for creating the batch input file and processing the results.

- Ideally, I want to create a front end to show the status of batch requests, allowing users to easily monitor and manage their batch requests. This could be a simple dashboard that displays the status of each batch request, along with options to view details and results.

## Potential Use Cases

1. LLM as a Judge: The batch request helper can be used to implement a system where an LLM acts as a judge for evaluating the quality of responses generated by other models. By batching evaluation requests, users can efficiently assess the performance of multiple models or prompts in a single API call.

2. Synthetic Data Generation: The helper can be used to generate large volumes of synthetic data for training or testing purposes. By batching requests for synthetic data generation, users can save on API costs and improve efficiency when creating datasets for machine learning models.

3. Bulk Document Labelling, Extraction, or Summarization: The batch request helper can be used to process large volumes of documents for tasks such as labelling, information extraction, or summarization. By batching these requests, users can efficiently handle large datasets and reduce the overhead associated with individual API calls.

4. Bulk Content Generation: The helper can be used to generate bulk content for applications such as marketing, social media, or content creation. By batching content generation requests, users can efficiently produce large volumes of content while managing API costs effectively.

5. Bulk Content Transformation: The batch request helper can be used to perform bulk transformations on content, such as translation, paraphrasing, or formatting. By batching these transformation requests, users can efficiently process large volumes of content while minimizing API costs.