from twilio.rest import Client

account_sid = "ACxxxxxxxx"
auth_token = "xxxxxxxx"

client = Client(account_sid, auth_token)

message = client.messages.create(
    body="Test Alert from Wildfire System",
    from_="+18382322734",
    to="+91994097XXXX"
)

print("SMS Sent:", message.sid)