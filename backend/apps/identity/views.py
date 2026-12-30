from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.middleware.csrf import get_token
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from .models import User
from .serializers import (
    LoginSerializer,
    MeSerializer,
    RegisterSerializer,
    TokenSerializer,
)
from .services import VerificationError, send_verification_email, verify_email


class AuthThrottle(AnonRateThrottle):
    rate = "20/min"


class CsrfView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request):
        return Response({"csrfToken": get_token(request)})


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [AuthThrottle]
    serializer_class = RegisterSerializer

    def post(self, request):
        s = RegisterSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        user = User.objects.create_user(
            d["email"],
            d["password"],
            full_name=d.get("full_name", ""),
            account_type=d["account_type"],
        )
        send_verification_email(user)
        return Response({"email": user.email, "verification_sent": True}, status=201)


class VerifyEmailView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [AuthThrottle]
    serializer_class = TokenSerializer

    def post(self, request):
        s = TokenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            verify_email(s.validated_data["token"])
        except VerificationError:
            return Response({"detail": "Invalid or expired token."}, status=400)
        return Response({"verified": True})


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [AuthThrottle]
    serializer_class = LoginSerializer

    def post(self, request):
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=s.validated_data["email"].lower(),
            password=s.validated_data["password"],
        )
        if user is None:
            return Response({"detail": "Invalid credentials."}, status=400)
        if settings.REQUIRE_EMAIL_VERIFICATION and not user.is_email_verified:
            return Response(
                {"detail": "Email not verified.", "code": "email_unverified"}, status=403
            )
        wanted = s.validated_data.get("account_type")
        if user.account_type and wanted and wanted != user.account_type:
            return Response(
                {
                    "detail": f"This email is registered as a {user.account_type.title()} account. "
                    f"Choose {user.account_type.title()} to sign in.",
                    "code": "wrong_account_type",
                },
                status=400,
            )
        login(request, user)
        request.session.pop("workspace_kind", None)
        return Response(MeSerializer(user).data)


class LogoutView(APIView):
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    serializer_class = MeSerializer

    def get(self, request):
        return Response(MeSerializer(request.user).data)
