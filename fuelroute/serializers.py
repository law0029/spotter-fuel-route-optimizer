from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=250)
    destination = serializers.CharField(max_length=250)
