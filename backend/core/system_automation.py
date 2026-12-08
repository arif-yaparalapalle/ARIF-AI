import os
import subprocess
from datetime import datetime

# Only explicitly approved applications are allowed.
ALLOWED_APPS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "paint": ["mspaint.exe"],
}

ALLOWED_WEBSITES = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
}

def open_application(app_name):
    app_name = app_name.lower().strip()

    if app_name not in ALLOWED_APPS:
        return {
            "success": False,
            "message": "This application is not allowed."
        }

    try:
        subprocess.Popen(ALLOWED_APPS[app_name])

        return {
            "success": True,
            "message": f"Opening {app_name}."
        }

    except Exception as error:
        return {
            "success": False,
            "message": f"Could not open application: {error}"
        }

def open_website(site_name):
    site_name = site_name.lower().strip()

    if site_name not in ALLOWED_WEBSITES:
        return {
            "success": False,
            "message": "This website is not in the approved list."
        }

    try:
        os.startfile(ALLOWED_WEBSITES[site_name])

        return {
            "success": True,
            "message": f"Opening {site_name}."
        }

    except Exception as error:
        return {
            "success": False,
            "message": f"Could not open website: {error}"
        }

def get_system_time():
    current_time = datetime.now().strftime("%I:%M %p")

    return {
        "success": True,
        "message": f"The current system time is {current_time}."
    }

def execute_automation(action, target=None):
    action = action.lower().strip()

    if action == "open_app":
        if not target:
            return {
                "success": False,
                "message": "Please specify an application."
            }

        return open_application(target)

    if action == "open_website":
        if not target:
            return {
                "success": False,
                "message": "Please specify a website."
            }

        return open_website(target)

    if action == "get_time":
        return get_system_time()

    return {
        "success": False,
        "message": "Unknown or unsupported automation action."
    }