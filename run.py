import uvicorn

if __name__ == "__main__":
    print("=" * 70)
    print("  ADVERSIQ PRO - Pharmaceutical Regulatory & Laboratory Verification")
    print("  Server starting at: http://127.0.0.1:8000")
    print("  Interactive Web UI: http://127.0.0.1:8000")
    print("  API Documentation : http://127.0.0.1:8000/docs")
    print("=" * 70)
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
