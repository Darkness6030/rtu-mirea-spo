import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def register_handlers(app: FastAPI) -> None:
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(psycopg.IntegrityError, integrity_error)


def fail(status, code):
    raise HTTPException(status, detail=code)


async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(
        {"error": {"code": exc.detail}}, status_code=exc.status_code, headers=exc.headers
    )


async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": {"code": "VALIDATION_ERROR"}}, status_code=422)


async def integrity_error(request: Request, exc: psycopg.IntegrityError):
    return JSONResponse({"error": {"code": "CONSTRAINT_CONFLICT"}}, status_code=409)
