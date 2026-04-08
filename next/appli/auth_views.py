from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.contrib import messages


def login_view(request):
    if request.user.is_authenticated:
        return redirect('index.html')
    if request.method == 'POST':
        user = authenticate(request, username=request.POST.get('username', ''), password=request.POST.get('password', ''))
        if user:
            login(request, user)
            messages.success(request, f"Bienvenue, {user.first_name or user.username} !")
            return redirect(request.GET.get('next', '/'))
        messages.error(request, "Identifiant ou mot de passe incorrect.")
    return render(request, 'auth/login.html')


def logout_view(request):
    logout(request)
    messages.success(request, "Vous avez été déconnecté.")
    return redirect('login')
