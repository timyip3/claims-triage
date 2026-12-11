"""Search the policy index.

Run with a query and optional --doc filter, for example:
python -m claims_triage.tools.index_search.policy_search_tool "is hail damage covered?"
"""
import argparse
import os

from azure.ai.projects.models import FunctionTool
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

from claims_triage.services.search.search_client import SearchClient

INDEX_NAME = "policies"


def search_tool() -> FunctionTool:
    """Create a custom function tool for the policy index."""
    return FunctionTool(
        name="search",
        description="Search the policy index for relevant information.",
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query.",
                },
                "doc_id": {
                    "type": "string",
                    "description": (
                        "Optional document ID to filter results. "
                        "Valid values are 'home', 'auto', or 'glass'."
                    ),
                },
                "top": {
                    "type": "integer",
                    "description": (
                        "The number of top results to return. Default is 5."
                    ),
                    "default": 5,
                },
            },
            "required": ["query"],
        },
    )


def search(query, doc_id=None, top=5):
    load_dotenv()
    credential = DefaultAzureCredential()
    flt = f"doc_id eq '{doc_id}'" if doc_id else None
    try:
        with SearchClient(os.environ["AZURE_SEARCH_ENDPOINT"], INDEX_NAME, credential) as client:
            results = client.search(query, filter=flt, top=top)
            return [
                {"id": r["id"], "score": r["@search.score"], "content": r["content"]}
                for r in results
            ]
    finally:
        credential.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--doc", choices=["home", "auto", "glass"])
    args = ap.parse_args()
    for hit in search(args.query, args.doc):
        print(f"{hit['id']}  (score {hit['score']:.2f})\n  {hit['content']}\n")
