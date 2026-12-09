"""Search the policy index. Usage: python src/search.py "is hail damage covered?" [--doc home]"""
import argparse
import os

from azure.identity import DefaultAzureCredential
from azure.search.documents import SearchClient
from dotenv import load_dotenv

INDEX_NAME = "policies"


def search(query, doc_id=None, top=3):
    load_dotenv()
    credential = DefaultAzureCredential()
    flt = f"doc_id eq '{doc_id}'" if doc_id else None
    try:
        with SearchClient(os.environ["AZURE_SEARCH_ENDPOINT"], INDEX_NAME, credential) as client:
            results = client.search(search_text=query, filter=flt, top=top)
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
