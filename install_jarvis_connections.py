"""Install optional Google and Microsoft account tools in an isolated runtime."""
import subprocess
from jarvis_tool_runtime import install

if __name__=='__main__':
    install(['keyring','google-auth-oauthlib','google-auth','msal'])
